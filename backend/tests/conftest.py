import os
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass, field
from typing import Any

import pytest

# Set before anything imports Settings: real credentials must never be needed
# to run the test suite.
os.environ.setdefault("LLM_API_KEY", "test-key")
os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://test:test@localhost:5432/test")
os.environ.setdefault("REDIS_URL", "redis://localhost:6379")

from app.agent.state import AgentEvent
from app.llm.client import StepComplete, TextDelta, ToolCallRequest


@dataclass
class Turn:
    """One scripted model reply."""

    text: str = ""
    tool_calls: tuple[ToolCallRequest, ...] = ()


@dataclass
class FakeLLM:
    """Stands in for the provider. Tests never make a network call."""

    turns: list[Turn] = field(default_factory=lambda: [Turn(text="Hello")])
    seen_messages: list[list[dict[str, Any]]] = field(default_factory=list)
    tools_offered: list[str] = field(default_factory=list)
    completions: list[str] = field(default_factory=list)

    async def stream_step(
        self, messages: Sequence[dict[str, Any]], tools: Sequence[dict[str, Any]] = ()
    ) -> AsyncIterator[TextDelta | StepComplete]:
        self.seen_messages.append(list(messages))
        self.tools_offered = [tool["function"]["name"] for tool in tools]
        turn = self.turns.pop(0) if self.turns else Turn(text="All done.")

        for character in turn.text:  # one delta per character, so streaming is real
            yield TextDelta(character)
        yield StepComplete(tool_calls=turn.tool_calls, input_tokens=10, output_tokens=5)

    async def complete(self, messages: Sequence[dict[str, Any]], max_tokens: int = 200) -> str:
        self.seen_messages.append(list(messages))
        return self.completions.pop(0) if self.completions else "context prefix"


@dataclass
class FakeEmbedder:
    """Deterministic vectors: same text in, same vector out, no network."""

    dimensions: int = 8
    calls: list[list[str]] = field(default_factory=list)

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        self.calls.append(list(texts))
        return [[float(len(text) % 10)] * self.dimensions for text in texts]

    async def embed_one(self, text: str) -> list[float]:
        return (await self.embed([text]))[0]


def call(name: str, arguments: str, call_id: str = "call-1") -> ToolCallRequest:
    return ToolCallRequest(id=call_id, name=name, arguments=arguments)


async def collect(events: AsyncIterator[AgentEvent]) -> list[AgentEvent]:
    return [event async for event in events]


def texts(events: Sequence[AgentEvent]) -> str:
    return "".join(event.text for event in events if event.type == "token")


@pytest.fixture
def fake_llm() -> FakeLLM:
    return FakeLLM()


@pytest.fixture
def fake_embedder() -> FakeEmbedder:
    return FakeEmbedder()
