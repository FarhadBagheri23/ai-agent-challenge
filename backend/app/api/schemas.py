import json
from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


class Health(BaseModel):
    status: Literal["ok"] = "ok"


class ErrorDetail(BaseModel):
    code: str
    message: str
    correlation_id: str


class ErrorResponse(BaseModel):
    error: ErrorDetail


class LoginRequest(BaseModel):
    # A plain bounded string, not EmailStr: that would pull in `email-validator`
    # to reject addresses the lookup rejects anyway by not matching a row.
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=1, max_length=200)


class MeOut(BaseModel):
    """The signed-in user and what is left of their allowance.

    No id and no tenant: the client renders with this, it never decides with it,
    and an id it does not have is an id it cannot be tricked into sending.
    """

    email: str
    display_name: str
    used: int
    remaining: int
    limit: int
    # When the oldest counted question ages out of the rolling window. None when
    # nothing has been spent.
    resets_at: datetime | None


class ChatRequest(BaseModel):
    # The server owns the transcript, so the client sends one turn, not a
    # history it could have edited.
    conversation_id: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    message: str = Field(min_length=1, max_length=4000)
    # Opaque confirmation ids this server issued in a confirm_required event.
    # Not tool names: the client must not be able to name what it approves, or
    # the human-in-the-loop gate is decoration. Single use, five minute expiry.
    approvals: list[str] = Field(default_factory=list, max_length=10)


# One conversation the client may store. Both bounds exist so a transcript
# cannot be used as free storage: forty turns matches MAX_TURNS in
# app/agent/memory.py, which is all the agent will ever replay anyway.
MAX_TURNS = 40
MAX_TURN_BYTES = 64_000


class ConversationIn(BaseModel):
    """What the client asks us to keep.

    `turns` is typed loosely on purpose. The server never reads inside a turn -
    it stores the transcript and hands it back to the same principal - so a
    schema here would be a mirror of a React component, and every change to how
    an answer renders would become a migration. What it does enforce is size.

    This is display state, never trusted state. The agent's own history is read
    from Redis on every request and nothing here is replayed to a model.
    """

    model_config = ConfigDict(extra="forbid")

    title: str = Field(default="", max_length=200)
    # `Any` is the point: opaque, bounded, echoed back. See above.
    turns: list[dict[str, Any]] = Field(default_factory=list, max_length=MAX_TURNS)

    @field_validator("turns")
    @classmethod
    def _bounded(cls, turns: list[dict[str, Any]]) -> list[dict[str, Any]]:
        if len(json.dumps(turns)) > MAX_TURN_BYTES:
            raise ValueError("transcript is too large")
        return turns


class ConversationSummary(BaseModel):
    """A sidebar row. No turns: fifty conversations of forty turns is megabytes
    to render a list of titles."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    title: str
    updated_at: datetime


class ConversationOut(ConversationSummary):
    turns: list[dict[str, Any]]


class ConversationList(BaseModel):
    items: list[ConversationSummary]
    total: int


class DocumentOut(BaseModel):
    """Response models exist so internal columns cannot leak by accident -
    `content` and `tenant_id` are deliberately not here."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    title: str
    filename: str
    status: str
    error: str | None
    created_at: datetime


class DocumentList(BaseModel):
    items: list[DocumentOut]
    total: int


class RunOut(BaseModel):
    """One recorded run. No question and no answer text - a run row is
    operational data, and reading it must not mean reading a conversation."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    model: str
    input_tokens: int
    output_tokens: int
    cost_usd: float
    latency_ms: int
    tools: list[str]
    cache_hit: bool
    grounded: bool
    error_code: str
    created_at: datetime


class RunList(BaseModel):
    items: list[RunOut]
    total: int
