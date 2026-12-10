"""Translate reusable runtime messages and tool schemas into Ollama chat calls."""

from typing import Any, Callable, Sequence

from agent_runtime.contracts import AgentTimeoutError, Message, ModelError, Tool, ToolCall
from backend.schemas import safe_error_detail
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
            raise AgentTimeoutError(
                safe_error_detail(exc, "Ollama did not respond within the request time limit.")
            ) from exc
        except RuntimeError as exc:
            raise ModelError(safe_error_detail(exc, "The Ollama request failed.")) from exc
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
    if type(raw) is not dict:
        raise ModelError("Ollama returned an invalid assistant message.")
    raw_content = raw.get("content")
    content = "" if raw_content is None else raw_content
    calls = raw.get("tool_calls")
    if calls is None:
        calls = []
    role = raw.get("role", "assistant")
    if type(role) is not str or role != "assistant" or type(content) is not str or type(calls) is not list:
        raise ModelError("Ollama returned an invalid assistant message.")

    tool_calls: list[ToolCall] = []
    for call in calls:
        if type(call) is not dict:
            raise ModelError("Ollama returned an invalid tool call.")
        function = call.get("function")
        if type(function) is not dict:
            raise ModelError("Ollama returned an invalid tool call.")
        name, arguments = function.get("name"), function.get("arguments")
        call_id = call.get("id")
        if (
            type(name) is not str
            or type(arguments) is not dict
            or (call_id is not None and type(call_id) is not str)
        ):
            raise ModelError("Ollama returned an invalid tool call.")
        tool_calls.append(ToolCall(name, arguments, call_id))

    return Message("assistant", content, tuple(tool_calls))
