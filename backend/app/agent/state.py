import time
from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import BaseModel


class BudgetExceededError(Exception):
    """Ends a run with a partial result and a reason. Never silently retried."""

    code = "budget_exceeded"

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.message = f"The agent stopped: {reason}."


@dataclass(frozen=True, slots=True)
class Budget:
    """An agent's blast radius is every credential, tool and API it can reach.
    A loop without one of these is a loop that bills you until someone notices."""

    max_steps: int = 10
    max_tool_calls: int = 20
    timeout_seconds: float = 120.0
    max_cost_usd: float = 0.50


@dataclass(frozen=True, slots=True)
class TokenPrice:
    """USD per million tokens. Zero means "unknown", so cost stays 0 and the
    step/tool/time limits are the ones doing the work."""

    input_per_mtok: float = 0.0
    output_per_mtok: float = 0.0

    def of(self, input_tokens: int, output_tokens: int) -> float:
        return (
            input_tokens * self.input_per_mtok + output_tokens * self.output_per_mtok
        ) / 1_000_000


@dataclass(slots=True)
class RunState:
    """Mutable counters for one run. Every limit is checked, never assumed."""

    budget: Budget = field(default_factory=Budget)
    started_at: float = field(default_factory=time.monotonic)
    steps: int = 0
    tool_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0

    @property
    def elapsed_seconds(self) -> float:
        return time.monotonic() - self.started_at

    def begin_step(self) -> None:
        if self.steps >= self.budget.max_steps:
            raise BudgetExceededError(f"step limit reached ({self.budget.max_steps})")
        if self.cost_usd >= self.budget.max_cost_usd:
            raise BudgetExceededError(f"cost limit reached (${self.budget.max_cost_usd})")
        self.steps += 1

    def begin_tool_call(self) -> None:
        if self.tool_calls >= self.budget.max_tool_calls:
            raise BudgetExceededError(f"tool call limit reached ({self.budget.max_tool_calls})")
        self.tool_calls += 1

    def add_usage(self, input_tokens: int, output_tokens: int, price: TokenPrice) -> None:
        self.input_tokens += input_tokens
        self.output_tokens += output_tokens
        self.cost_usd += price.of(input_tokens, output_tokens)


# --- events streamed to the client ------------------------------------------
# Mirrored by frontend/src/types/api.ts. Change one, change the other.


class TokenEvent(BaseModel):
    type: Literal["token"] = "token"
    text: str


class ToolStartEvent(BaseModel):
    type: Literal["tool_start"] = "tool_start"
    tool: str
    arguments: dict[str, Any]


class ToolResultEvent(BaseModel):
    type: Literal["tool_result"] = "tool_result"
    tool: str
    result: str
    ok: bool = True


class ConfirmRequiredEvent(BaseModel):
    """The run stops here. The client shows the arguments to a human and, if
    they agree, re-sends with `confirmation_id` in `approvals`.

    The id is minted by the server and means one exact call. The client cannot
    forge it, cannot widen it to different arguments, and cannot reuse it.
    """

    type: Literal["confirm_required"] = "confirm_required"
    tool: str
    arguments: dict[str, Any]
    confirmation_id: str = ""  # filled in by app/agent/agent.py, never by the client


class ErrorEvent(BaseModel):
    type: Literal["error"] = "error"
    code: str
    message: str


class DoneEvent(BaseModel):
    """The last event of a run, and the only place its totals are stated.

    `run_conversation` sees a run only as this stream of events, so anything not
    on here cannot be persisted afterwards without the executor growing a second
    way to report itself. Tokens and duration are here for that reason - and the
    frontend can show what an answer cost, which is the cheapest possible
    argument that the cost axis was taken seriously.
    """

    type: Literal["done"] = "done"
    steps: int
    tool_calls: int
    cost_usd: float
    input_tokens: int = 0
    output_tokens: int = 0
    duration_ms: int = 0


AgentEvent = (
    TokenEvent | ToolStartEvent | ToolResultEvent | ConfirmRequiredEvent | ErrorEvent | DoneEvent
)
