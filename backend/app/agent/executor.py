import asyncio
import logging
import time
from collections.abc import AsyncIterator, Sequence

from pydantic import ValidationError

from app.agent.memory import call_fingerprint
from app.agent.state import (
    AgentEvent,
    Budget,
    BudgetExceededError,
    ConfirmRequiredEvent,
    DoneEvent,
    ErrorEvent,
    RunState,
    TokenEvent,
    TokenPrice,
    ToolResultEvent,
    ToolStartEvent,
)
from app.llm.client import (
    LLMClient,
    LLMError,
    StepComplete,
    TextDelta,
    ToolCallRequest,
    WireMessage,
)
from app.prompts.loader import load_prompt
from app.tools.base import ToolError, ToolNotPermittedError, ToolRegistry

logger = logging.getLogger(__name__)


def _tool_message(call_id: str, content: str) -> WireMessage:
    return {"role": "tool", "tool_call_id": call_id, "content": content}


def _assistant_message(text: str, calls: Sequence[ToolCallRequest]) -> WireMessage:
    """The model's own turn, replayed back to it so the next step has context."""
    return {
        "role": "assistant",
        "content": text or None,
        "tool_calls": [
            {
                "id": call.id,
                "type": "function",
                "function": {"name": call.name, "arguments": call.arguments},
            }
            for call in calls
        ],
    }


async def run(
    llm: LLMClient,
    registry: ToolRegistry,
    history: Sequence[dict[str, str]],
    *,
    run_id: str,
    principal: str,
    scopes: frozenset[str],
    # Fingerprints of exact calls a human approved, from ConfirmationStore.
    # Never tool names from the request body - that would let the client waive
    # its own confirmation gate.
    approved_calls: frozenset[str] = frozenset(),
    budget: Budget | None = None,
    price: TokenPrice | None = None,
) -> AsyncIterator[AgentEvent]:
    """The ReAct loop: think, call a tool, read the result, repeat.

    Bounded by `budget` on every axis, so it cannot run away. Yields events
    rather than returning an answer, so the caller can stream and a run that
    stops early still delivers the partial result and the reason.

    The system prompt, the tool definitions and any retrieved context are three
    separate blocks. User input is never interpolated into the first one.
    """
    state = RunState(budget=budget or Budget())
    price = price or TokenPrice()
    tools = registry.available(scopes)  # the model never sees what it may not call
    schemas = [tool.as_function_schema() for tool in tools]

    wire: list[WireMessage] = [{"role": "system", "content": load_prompt("system")}]
    wire += [{"role": turn["role"], "content": turn["content"]} for turn in history]

    try:
        # Covers the whole run including slow tools. The consumer's read speed
        # counts towards it, which is what you want for a hung client too.
        async with asyncio.timeout(state.budget.timeout_seconds):
            while True:
                state.begin_step()
                calls: tuple[ToolCallRequest, ...] = ()
                spoken: list[str] = []

                async for item in llm.stream_step(wire, schemas):
                    if isinstance(item, TextDelta):
                        spoken.append(item.text)
                        yield TokenEvent(text=item.text)
                    elif isinstance(item, StepComplete):
                        calls = item.tool_calls
                        state.add_usage(item.input_tokens, item.output_tokens, price)

                if not calls:
                    logger.info(
                        "agent_done",
                        extra={
                            "run_id": run_id,
                            "principal": principal,
                            "steps": state.steps,
                            "tool_calls": state.tool_calls,
                            "tokens": state.input_tokens + state.output_tokens,
                            "cost_usd": round(state.cost_usd, 6),
                            "duration_ms": round(state.elapsed_seconds * 1000),
                        },
                    )
                    yield DoneEvent(
                        steps=state.steps,
                        tool_calls=state.tool_calls,
                        cost_usd=round(state.cost_usd, 6),
                        input_tokens=state.input_tokens,
                        output_tokens=state.output_tokens,
                        duration_ms=round(state.elapsed_seconds * 1000),
                    )
                    return

                wire.append(_assistant_message("".join(spoken), calls))

                for call in calls:
                    state.begin_tool_call()
                    tool = registry.get(call.name)
                    if not tool.permitted_for(scopes):
                        # Defence in depth: it was never offered, so getting here
                        # means something upstream is wrong. Fail closed.
                        raise ToolNotPermittedError

                    try:
                        args = tool.args.model_validate_json(call.arguments)
                    except ValidationError as exc:
                        # The model wrote bad arguments. Hand the schema errors
                        # back so it can fix them; do not abort the run.
                        detail = (
                            f"invalid arguments: {exc.error_count()} problem(s):"
                            f" {exc.errors(include_url=False)}"
                        )
                        yield ToolResultEvent(tool=tool.name, result=detail, ok=False)
                        wire.append(_tool_message(call.id, detail))
                        continue

                    arguments = args.model_dump()
                    if (
                        tool.requires_confirmation
                        and call_fingerprint(tool.name, arguments) not in approved_calls
                    ):
                        yield ConfirmRequiredEvent(tool=tool.name, arguments=arguments)
                        return

                    yield ToolStartEvent(tool=tool.name, arguments=args.model_dump())
                    started = time.monotonic()
                    try:
                        result, ok = await tool.handler(args), True
                    except Exception as exc:  # a tool failing is data for the model, not a 500
                        logger.exception("tool %s failed [%s]", tool.name, run_id)
                        result, ok = f"tool failed: {exc}", False

                    logger.info(
                        "agent_tool",
                        extra={
                            "run_id": run_id,
                            "step": state.steps,
                            "principal": principal,
                            "tool": tool.name,
                            # Keys only. Values can carry PII and this is a log line.
                            "argument_keys": sorted(args.model_dump().keys()),
                            "ok": ok,
                            "duration_ms": round((time.monotonic() - started) * 1000),
                            "tokens": state.input_tokens + state.output_tokens,
                            "cost_usd": round(state.cost_usd, 6),
                        },
                    )
                    yield ToolResultEvent(tool=tool.name, result=result, ok=ok)
                    wire.append(_tool_message(call.id, result))

    except BudgetExceededError as exc:
        logger.warning("agent stopped: %s [%s]", exc.code, run_id)
        yield ErrorEvent(code=exc.code, message=exc.message)
    except ToolError as exc:
        logger.warning("agent stopped: %s [%s]", exc.code, run_id)
        yield ErrorEvent(code=exc.code, message=exc.message)
    except LLMError:
        logger.exception("agent stopped: provider failed [%s]", run_id)
        yield ErrorEvent(
            code="llm_unavailable", message="The model provider did not answer. Try again."
        )
    except TimeoutError:
        logger.warning("agent timed out after %.1fs [%s]", state.elapsed_seconds, run_id)
        yield ErrorEvent(
            code="budget_exceeded",
            message=f"The agent stopped: it ran past {state.budget.timeout_seconds:.0f}s.",
        )
