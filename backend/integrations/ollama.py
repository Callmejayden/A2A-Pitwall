"""Translate reusable runtime messages and tool schemas into Ollama chat calls."""

from typing import Any, Callable, Sequence

from agent_runtime.contracts import AgentTimeoutError, Message, ModelError, Tool, ToolCall
from harness.ollama_harness import OllamaTimeoutError, chat_message


class OllamaProvider:
    name = "ollama_harness.chat_message"

    def __init__(self, request: Callable[..., dict[str, Any]] = chat_message) -> None:
        self.request = request

    def complete(
        self, model: str, messages: Sequence[Message], tools: Sequence[Tool], *, timeout: float,
    ) -> Message:
        definitions = [
            {"type": "function", "function": {
                "name": tool.name, "description": tool.description, "parameters": tool.parameters,
            }}
            for tool in tools
        ]
        try:
            raw = self.request(model, [_to_ollama(message) for message in messages], tools=definitions, timeout=timeout)
        except OllamaTimeoutError as exc:
            raise AgentTimeoutError(str(exc)) from exc
        except RuntimeError as exc:
            raise ModelError(str(exc)) from exc
        return _from_ollama(raw)


def _to_ollama(message: Message) -> dict[str, Any]:
    raw: dict[str, Any] = {"role": message.role, "content": message.content}
    if message.tool_name is not None:
        raw["tool_name"] = message.tool_name
    if message.calls:
        tool_calls = []
        for index, call in enumerate(message.calls):
            entry: dict[str, Any] = {
                "function": {"index": index, "name": call.name, "arguments": call.arguments},
            }
            if call.call_id is not None:
                entry["id"] = call.call_id
            tool_calls.append(entry)
        raw["tool_calls"] = tool_calls
    return raw


def _from_ollama(raw: dict[str, Any]) -> Message:
    if not isinstance(raw, dict):
        raise ModelError("Ollama returned an invalid assistant message.")
    content = "" if raw.get("content") is None else raw.get("content")
    calls = raw.get("tool_calls")
    if calls is None:
        calls = []
    if raw.get("role", "assistant") != "assistant" or not isinstance(content, str) or not isinstance(calls, list):
        raise ModelError("Ollama returned an invalid assistant message.")

    tool_calls: list[ToolCall] = []
    for call in calls:
        function = call.get("function") if isinstance(call, dict) else None
        if not isinstance(function, dict):
            raise ModelError("Ollama returned an invalid tool call.")
        name, arguments = function.get("name"), function.get("arguments")
        if not isinstance(name, str) or not isinstance(arguments, dict):
            raise ModelError("Ollama returned an invalid tool call.")
        call_id = call.get("id")
        tool_calls.append(ToolCall(name, arguments, call_id if isinstance(call_id, str) else None))

    return Message("assistant", content, tuple(tool_calls))
