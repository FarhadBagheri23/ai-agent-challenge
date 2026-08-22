import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from redis.asyncio import Redis

from app.agent.state import BudgetExceededError
from app.api.deps import NotAuthenticatedError, QuotaExceededError, RateLimitedError
from app.api.routes import admin, auth, chat, conversations, documents
from app.api.schemas import Health
from app.core.config import get_settings
from app.core.logging import configure_logging
from app.db.session import get_engine
from app.ingestion.parser import UnsupportedFileError
from app.llm.client import LLMError
from app.tools.base import ToolError
from app.worker.queue import create_queue

logger = logging.getLogger(__name__)

# The multipart envelope (boundaries, part headers) rides along with the file, so
# a legitimate Content-Length is always a little over the bytes we keep.
MULTIPART_OVERHEAD_BYTES = 4096


def security_headers(debug: bool) -> dict[str, str]:
    """With docs off, this API returns nothing but JSON, so nothing needs to
    load. The CDN and image allowances exist only to render /docs, so they are
    granted only when /docs is actually served."""
    policy = "default-src 'none'; frame-ancestors 'none'"
    if debug:
        policy += (
            "; script-src 'self' https://cdn.jsdelivr.net"
            "; style-src 'self' https://cdn.jsdelivr.net"
            "; img-src 'self' data: https://fastapi.tiangolo.com; connect-src 'self'"
        )
    return {
        "X-Content-Type-Options": "nosniff",
        "Referrer-Policy": "no-referrer",
        "Strict-Transport-Security": "max-age=31536000; includeSubDomains",
        "Content-Security-Policy": policy,
    }


# Exceptions the API knows how to translate. Everything else is a 500 with a
# correlation id and no detail.
STATUS_BY_ERROR: list[tuple[type[Exception], int]] = [
    (NotAuthenticatedError, 401),
    # 429 like a rate limit, but a different `code` - the client shows "you have
    # used your allowance", not "slow down", and those need different words.
    (QuotaExceededError, 429),
    (RateLimitedError, 429),
    (UnsupportedFileError, 415),
    (BudgetExceededError, 400),
    (ToolError, 400),
    (LLMError, 502),
]


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    configure_logging(settings.debug)
    app.state.redis = Redis.from_url(settings.redis_url, decode_responses=True)
    app.state.queue = await create_queue(settings.redis_url)
    try:
        yield
    finally:
        await app.state.redis.aclose()
        await app.state.queue.aclose()
        await get_engine(settings.database_url, settings.debug).dispose()


def _error(code: str, message: str, correlation_id: str, status: int) -> JSONResponse:
    return JSONResponse(
        status_code=status,
        content={"error": {"code": code, "message": message, "correlation_id": correlation_id}},
    )


def register_error_handlers(app: FastAPI) -> None:
    """One place translates exceptions to HTTP. Clients get a code and an id;
    stack traces and provider messages stay in the logs."""

    async def handle_known(_: Request, exc: Exception) -> JSONResponse:
        correlation_id = str(uuid4())
        status = next(code for kind, code in STATUS_BY_ERROR if isinstance(exc, kind))
        code = getattr(exc, "code", "error")
        message = getattr(exc, "message", "Request failed.")
        logger.warning("handled error", extra={"code": code, "correlation_id": correlation_id})
        return _error(code, message, correlation_id, status)

    for kind, _status in STATUS_BY_ERROR:
        app.add_exception_handler(kind, handle_known)

    @app.exception_handler(Exception)
    async def handle_unexpected(_: Request, exc: Exception) -> JSONResponse:
        correlation_id = str(uuid4())
        logger.exception("unhandled error", extra={"correlation_id": correlation_id})
        return _error("internal_error", "Something went wrong.", correlation_id, 500)


def create_app() -> FastAPI:
    settings = get_settings()
    # Docs map the whole API surface. Useful locally, a free favour to a stranger
    # in production - so they exist only when DEBUG is on.
    app = FastAPI(
        title="StarCoach API",
        version="0.1.0",
        debug=settings.debug,
        lifespan=lifespan,
        docs_url="/docs" if settings.debug else None,
        redoc_url=None,
        openapi_url="/openapi.json" if settings.debug else None,
    )
    headers = security_headers(settings.debug)
    max_body_bytes = settings.max_upload_bytes + MULTIPART_OVERHEAD_BYTES

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,  # explicit list, never "*"
        allow_credentials=True,
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type"],
    )

    # Declared first, so it ends up inside the header middleware below and the
    # 413 it returns is still given the security headers.
    @app.middleware("http")
    async def reject_oversized_body(request: Request, call_next: Any) -> Any:
        """Refuse on the declared length, before anything reads the body.

        This has to be middleware: FastAPI reads and spools the whole request
        before it resolves dependencies or enters the endpoint, so a check in
        either of those places runs after the disk is already full. Content-Length
        is client-supplied, so a liar simply gets caught by the exact limit in
        the upload route instead.
        """
        declared = request.headers.get("content-length", "")
        if declared.isdigit() and int(declared) > max_body_bytes:
            return _error(
                "payload_too_large",
                f"Maximum upload size is {settings.max_upload_bytes} bytes.",
                str(uuid4()),
                413,
            )
        return await call_next(request)

    @app.middleware("http")
    async def add_security_headers(request: Request, call_next: Any) -> Any:
        response = await call_next(request)
        response.headers.update(headers)
        return response

    register_error_handlers(app)
    app.include_router(auth.router, prefix="/api/v1")
    app.include_router(auth.me_router, prefix="/api/v1")
    app.include_router(chat.router, prefix="/api/v1")
    app.include_router(conversations.router, prefix="/api/v1")
    app.include_router(documents.router, prefix="/api/v1")
    # No /api/v1 prefix: a scraper expects /metrics, and these are operator
    # routes rather than part of the versioned product API.
    app.include_router(admin.router)

    @app.get("/health", response_model=Health, tags=["ops"])
    async def health() -> Health:
        return Health()

    return app


app = create_app()
