from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel


class ToolError(Exception):
    """Base for tool-layer failures the API knows how to translate."""

    code = "tool_error"
    message = "The agent could not use a tool."


class UnknownToolError(ToolError):
    code = "unknown_tool"
    message = "The agent asked for a tool that does not exist."


class ToolNotPermittedError(ToolError):
    """Fail closed: the caller's scopes did not cover the tool. The model never
    sees tools it cannot use, so reaching this means something is wrong."""

    code = "tool_not_permitted"
    message = "That tool is not available to you."


@dataclass(frozen=True, slots=True)
class Tool:
    """One narrow, typed capability.

    `search_orders(user_id, status)`, never `query_database(sql)`. The model is
    an untrusted client of your own API, so `args` is the real validation layer,
    `scopes` is the real permission check, and neither lives in the prompt.
    """

    name: str
    description: str
    args: type[BaseModel]
    handler: Callable[[Any], Awaitable[str]]
    scopes: frozenset[str] = frozenset()
    # True for anything irreversible: deleting, sending, paying, publishing,
    # writing to prod. The run pauses for a human no matter how sure the model is.
    requires_confirmation: bool = False

    def permitted_for(self, scopes: frozenset[str]) -> bool:
        return self.scopes <= scopes

    def as_function_schema(self) -> dict[str, Any]:
        """Pydantic already knows the shape - no hand-written JSON schema."""
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.args.model_json_schema(),
            },
        }


@dataclass(slots=True)
class ToolRegistry:
    _tools: dict[str, Tool] = field(default_factory=dict)

    def __init__(self, tools: Iterable[Tool] = ()) -> None:
        self._tools = {}
        for tool in tools:
            self.register(tool)

    def register(self, tool: Tool) -> None:
        if tool.name in self._tools:
            raise ValueError(f"tool {tool.name!r} is already registered")
        self._tools[tool.name] = tool

    def get(self, name: str) -> Tool:
        try:
            return self._tools[name]
        except KeyError as exc:
            raise UnknownToolError from exc

    def available(self, scopes: frozenset[str]) -> list[Tool]:
        """Only what this caller may actually run. A tool the model never sees
        is a tool it cannot be talked into calling."""
        return [tool for tool in self._tools.values() if tool.permitted_for(scopes)]
