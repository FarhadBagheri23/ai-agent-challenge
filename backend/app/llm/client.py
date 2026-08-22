import logging
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass
from typing import Any, cast

from openai import APIError, AsyncOpenAI
from openai.types.chat import ChatCompletionMessageParam

from app.core.config import Settings

logger = logging.getLogger(__name__)

# ponytail: the provider's own message shape, passed straight back to it. A
# neutral message type with a tool-call variant would be ~60 lines of converter
# for one consumer. Only app/agent/executor.py builds these dicts.
WireMessage = dict[str, Any]


class LLMError(Exception):
    """The provider did not answer. Callers translate this to a 502."""


@dataclass(frozen=True, slots=True)
class ToolCallRequest:
    """What the model asked for. `arguments` is a raw JSON string written by a
    model: untrusted input, validated against the tool's schema before use."""

    id: str
    name: str
    arguments: str


@dataclass(frozen=True, slots=True)
class TextDelta:
    text: str


@dataclass(frozen=True, slots=True)
class StepComplete:
    tool_calls: tuple[ToolCallRequest, ...] = ()
    input_tokens: int = 0
    output_tokens: int = 0


class LLMClient:
    """One of two files that talk to a model provider (the other embeds).

    ponytail: one implementation, no Protocol above it. The OpenAI SDK with a
    configurable base_url already speaks to every OpenAI-compatible gateway, so
    switching providers is an env var. Handed an Anthropic key instead? Rewrite
    `stream_step` - nothing outside this package imports the SDK.
    """

    def __init__(self, settings: Settings, model: str | None = None) -> None:
        self._client = AsyncOpenAI(
            api_key=settings.llm_api_key,
            base_url=settings.llm_base_url,
            timeout=settings.llm_timeout_seconds,
            max_retries=settings.llm_max_retries,  # exponential backoff, capped
        )
        # Callers doing classification rather than writing pass the cheap model.
        self._model = model or settings.llm_model
        self._report_usage = settings.llm_report_usage

    async def complete(self, messages: Sequence[WireMessage], max_tokens: int = 200) -> str:
        """Single shot, no streaming. Used by ingestion, not by the agent."""
        try:
            response = await self._client.chat.completions.create(
                model=self._model,
                messages=cast(list[ChatCompletionMessageParam], list(messages)),
                max_tokens=max_tokens,
            )
        except APIError as exc:
            logger.exception("llm request failed")
            raise LLMError from exc
        return response.choices[0].message.content or ""

    async def stream_step(
        self,
        messages: Sequence[WireMessage],
        tools: Sequence[dict[str, Any]] = (),
    ) -> AsyncIterator[TextDelta | StepComplete]:
        """One turn: text deltas as they arrive, then exactly one StepComplete
        carrying whatever tools the model decided to call."""
        options: dict[str, Any] = {}
        if tools:
            options["tools"] = list(tools)
        if self._report_usage:
            # Some gateways reject this. Set LLM_REPORT_USAGE=false there; you
            # lose cost tracking, not the run.
            options["stream_options"] = {"include_usage": True}

        pending: dict[int, dict[str, str]] = {}
        input_tokens = output_tokens = 0

        try:
            stream = await self._client.chat.completions.create(
                model=self._model,
                messages=cast(list[ChatCompletionMessageParam], list(messages)),
                stream=True,
                **options,
            )
            async for chunk in stream:
                if chunk.usage:
                    input_tokens = chunk.usage.prompt_tokens
                    output_tokens = chunk.usage.completion_tokens
                if not chunk.choices:
                    continue

                delta = chunk.choices[0].delta
                if delta.content:
                    yield TextDelta(delta.content)

                for fragment in delta.tool_calls or []:
                    slot = pending.setdefault(
                        fragment.index, {"id": "", "name": "", "arguments": ""}
                    )
                    if fragment.id:
                        slot["id"] = fragment.id
                    if fragment.function:
                        if fragment.function.name:
                            slot["name"] = fragment.function.name
                        if fragment.function.arguments:
                            slot["arguments"] += fragment.function.arguments
        except APIError as exc:
            # Log the provider's message for us, never for the client.
            logger.exception("llm request failed")
            raise LLMError from exc

        yield StepComplete(
            tool_calls=tuple(
                ToolCallRequest(id=slot["id"], name=slot["name"], arguments=slot["arguments"])
                for _, slot in sorted(pending.items())
            ),
            input_tokens=input_tokens,
            output_tokens=output_tokens,
        )
