import json
import logging
from collections.abc import AsyncIterator
from typing import Any

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse

from app.agent.agent import run_conversation
from app.api.deps import (
    DbDep,
    EmbedderDep,
    LLMDep,
    PrincipalDep,
    RedisDep,
    SettingsDep,
    enforce_quota,
    get_principal,
    rate_limit,
)
from app.api.schemas import ChatRequest

logger = logging.getLogger(__name__)

# Three gates, all at router construction so a route added later inherits them:
# who you are, how fast you may ask, and how many you have left this week.
# `enforce_quota` already depends on the principal - `get_principal` is named
# here anyway so the requirement is visible at the router rather than implied.
router = APIRouter(
    prefix="/chat",
    tags=["chat"],
    dependencies=[Depends(get_principal), Depends(rate_limit), Depends(enforce_quota)],
)


def _sse(event: dict[str, Any]) -> str:
    return f"data: {json.dumps(event, ensure_ascii=False)}\n\n"


# No response_model: this is a stream, not a body. The event shapes live in
# app/agent/state.py and are mirrored in frontend/src/types/api.ts.
@router.post("")
async def chat(
    body: ChatRequest,
    llm: LLMDep,
    embedder: EmbedderDep,
    session: DbDep,
    redis: RedisDep,
    settings: SettingsDep,
    principal: PrincipalDep,
) -> StreamingResponse:
    async def events() -> AsyncIterator[str]:
        try:
            async for event in run_conversation(
                llm=llm,
                embedder=embedder,
                session=session,
                redis=redis,
                settings=settings,
                principal=principal,
                conversation_id=body.conversation_id,
                message=body.message,
                approvals=body.approvals,
            ):
                yield _sse(event.model_dump())
        except Exception:
            # Status and headers already went out, so the exception handler
            # cannot reach the client. Report it inside the stream instead, and
            # keep the detail in the log where it belongs.
            logger.exception("chat stream crashed")
            yield _sse(
                {"type": "error", "code": "internal_error", "message": "Something went wrong."}
            )

    return StreamingResponse(events(), media_type="text/event-stream")
