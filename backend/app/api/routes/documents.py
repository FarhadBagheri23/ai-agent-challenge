import asyncio
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, File, HTTPException, Path, Query, UploadFile, status
from sqlalchemy import func, select

from app.api.deps import DbDep, PrincipalDep, QueueDep, SettingsDep, get_principal, rate_limit
from app.api.schemas import DocumentList, DocumentOut
from app.db.models import Document
from app.ingestion.parser import UnsupportedFileError, parse
from app.worker.queue import QUEUE_NAME

MAX_PAGE_SIZE = 100

router = APIRouter(
    prefix="/documents",
    tags=["documents"],
    dependencies=[Depends(get_principal), Depends(rate_limit)],
)


@router.post("", response_model=DocumentOut, status_code=status.HTTP_202_ACCEPTED)
async def upload(
    session: DbDep,
    queue: QueueDep,
    settings: SettingsDep,
    principal: PrincipalDep,
    file: Annotated[UploadFile, File()],
) -> Document:
    """Accept, store, enqueue. The parsing and embedding happen in the worker.

    An oversized body was already refused by `reject_oversized_body` in
    app/main.py - that has to happen in middleware, because FastAPI reads the
    body before it resolves dependencies. This read is the exact limit.
    """
    data = await file.read(settings.max_upload_bytes + 1)
    if len(data) > settings.max_upload_bytes:
        raise HTTPException(
            status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"Maximum upload size is {settings.max_upload_bytes} bytes.",
        )
    if not data:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="The file is empty.")

    filename = file.filename or "upload"
    try:
        # Fail here, while the user is watching, rather than in a worker later.
        # In a thread: parsing a PDF is CPU-bound, and doing it inline would
        # freeze every other request on this worker for its duration - which is
        # a denial of service anyone can trigger with one ugly file.
        await asyncio.to_thread(parse, filename, data)
    except UnsupportedFileError as exc:
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, detail=exc.message) from exc
    except Exception as exc:  # a corrupt file is the user's problem to fix, not a 500
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, detail="That file could not be read."
        ) from exc

    document = Document(
        tenant_id=principal.tenant_id,
        # An upload belongs to whoever sent it, never to the tenant at large.
        # This is copied onto every chunk at ingest, which is where retrieval
        # enforces it.
        owner_id=principal.id,
        title=filename.rsplit(".", 1)[0][:500],
        filename=filename,
        content=data,
        status="pending",
    )
    session.add(document)
    await session.commit()
    await session.refresh(document)

    await queue.enqueue_job("ingest_document", str(document.id), _queue_name=QUEUE_NAME)
    return document


@router.get("", response_model=DocumentList)
async def list_documents(
    session: DbDep,
    principal: PrincipalDep,
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> DocumentList:
    # Their own uploads only. The crawled corpus is owned by SHARED and is
    # deliberately not listed here - it is 1143 pages of Liara's documentation,
    # not something this user manages. Both conditions are in the query, never
    # applied after it.
    where = (Document.tenant_id == principal.tenant_id) & (Document.owner_id == principal.id)
    total = await session.scalar(select(func.count()).select_from(Document).where(where)) or 0
    rows = await session.scalars(
        select(Document)
        .where(where)
        .order_by(Document.created_at.desc())
        .limit(limit)
        .offset(offset)
    )
    return DocumentList(items=[DocumentOut.model_validate(row) for row in rows], total=total)


@router.get("/{document_id}", response_model=DocumentOut)
async def get_document(
    session: DbDep,
    principal: PrincipalDep,
    document_id: Annotated[UUID, Path()],
) -> Document:
    document = await session.scalar(
        select(Document).where(
            Document.id == document_id,
            Document.tenant_id == principal.tenant_id,
            Document.owner_id == principal.id,
        )
    )
    if document is None:
        # 404, not 403: the caller must not learn that someone else's id exists.
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="No such document.")
    return document
