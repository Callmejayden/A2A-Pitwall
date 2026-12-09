"""Types shared by the runner, tool registrations, and model adapters."""

from dataclasses import dataclass
from typing import Any, Callable, Literal, Protocol, Sequence


@dataclass(frozen=True)
class ToolCall:
    name: str
    arguments: dict[str, Any]
    call_id: str | None = None


@dataclass(frozen=True)
class Message:
    role: Literal["system", "user", "assistant", "tool"]
    content: str
    calls: tuple[ToolCall, ...] = ()
    tool_name: str | None = None
    tool_call_id: str | None = None


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    parameters: dict[str, Any]
    invoke: Callable[[dict[str, Any]], Any]


@dataclass(frozen=True)
class Skill:
    name: str
    description: str
    instructions: str


class ModelError(RuntimeError):
    """A provider failure whose message is safe to display to the caller."""


class AgentTimeoutError(RuntimeError):
    """The agent run or model request exceeded its time limit."""


class AgentCancelledError(RuntimeError):
    """The agent run was cancelled before completion."""


class ModelProvider(Protocol):
    name: str

    def complete(
        self, model: str, messages: Sequence[Message], tools: Sequence[Tool], *, timeout: float,
    ) -> Message: ...
