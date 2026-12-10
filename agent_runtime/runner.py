"""Execute one turn using a provider, instructions, and an explicit tool allowlist."""

from dataclasses import dataclass
import json
import math
import sys
import threading
from time import monotonic
from typing import Callable

from .contracts import (
    AgentCancelledError,
    AgentTimeoutError,
    Message,
    ModelError,
    ModelProvider,
    Skill,
    Tool,
    ToolCall,
)

Trace = Callable[[str, str], None]
MAX_TOOL_RESULT_BYTES = 16_000
MAX_TIMEOUT_SECONDS = 86_400
MAX_ARGUMENT_DEPTH = 64
MAX_ARGUMENT_NODES = 10_000


def _sanitize_utf8(text: str) -> str:
    return str.encode(text, "utf-8", errors="replace").decode("utf-8")


def _sanitize_leaf(value: object) -> object:
    value_type = type(value)
    if value_type is str:
        return _sanitize_utf8(value)  # type: ignore[arg-type]
    if value is None or value_type is bool:
        return value
    if value_type is int:
        int_val: int = value  # type: ignore[assignment]
        max_digits = sys.get_int_max_str_digits() or 4300
        if int_val.bit_length() > (max_digits * 3322) // 1000 + 1:
            raise ValueError("Tool arguments contain an integer exceeding the digit limit.")
        if int_val.bit_length() > (max_digits - 1) * 3:
            text = str(int_val)
            digit_count = len(text) - (1 if int_val < 0 else 0)
            if digit_count > max_digits:
                raise ValueError("Tool arguments contain an integer exceeding the digit limit.")
        return int_val
    if value_type is float:
        if not math.isfinite(value):  # type: ignore[arg-type]
            raise ValueError("Tool arguments must not contain non-finite floats.")
        return value
    raise ValueError("Tool arguments must contain only JSON-compatible values.")


def _sanitize_arguments(arguments: dict[object, object]) -> dict[str, object]:
    if type(arguments) is not dict:
        raise ValueError("Tool arguments must be a dictionary.")

    def _make_frame(obj: object) -> tuple[object, int, str, object, object, object]:
        obj_type = type(obj)
        if obj_type is dict:
            return (obj, id(obj), "dict", iter(obj.items()), {}, None)
        if obj_type is list:
            return (obj, id(obj), "list", iter(obj), [], None)
        if obj_type is tuple:
            return (obj, id(obj), "tuple", iter(obj), [], None)
        raise ValueError("Tool arguments must contain only JSON-compatible values.")

    active_ids = {id(arguments)}
    stack: list[tuple[object, int, str, object, object, object]] = [_make_frame(arguments)]
    node_count = 1

    while stack:
        obj, obj_id, kind, iterator, acc, _pending_key = stack[-1]
        try:
            item = next(iterator)  # type: ignore[arg-type]
        except StopIteration:
            stack.pop()
            active_ids.remove(obj_id)
            completed: object = tuple(acc) if kind == "tuple" else acc  # type: ignore[arg-type]
            if not stack:
                return completed  # type: ignore[return-value]
            p_obj, p_id, p_kind, p_iter, p_acc, p_key = stack[-1]
            if p_kind == "dict":
                p_acc[p_key] = completed  # type: ignore[index]
                stack[-1] = (p_obj, p_id, p_kind, p_iter, p_acc, None)
            else:
                p_acc.append(completed)  # type: ignore[union-attr]
            continue

        node_count += 1
        if node_count > MAX_ARGUMENT_NODES:
            raise ValueError("Tool arguments exceed the maximum size.")

        if kind == "dict":
            raw_key, raw_val = item
            if type(raw_key) is not str:
                raise ValueError("Tool argument keys must be strings.")
            key = _sanitize_utf8(raw_key)
            if type(raw_val) in (dict, list, tuple):
                if id(raw_val) in active_ids:
                    raise ValueError("Cyclic tool arguments are not allowed.")
                if len(stack) >= MAX_ARGUMENT_DEPTH:
                    raise ValueError("Tool arguments exceed the maximum nesting depth.")
                active_ids.add(id(raw_val))
                stack[-1] = (obj, obj_id, kind, iterator, acc, key)
                stack.append(_make_frame(raw_val))
            else:
                acc[key] = _sanitize_leaf(raw_val)  # type: ignore[index]
        else:
            if type(item) in (dict, list, tuple):
                if id(item) in active_ids:
                    raise ValueError("Cyclic tool arguments are not allowed.")
                if len(stack) >= MAX_ARGUMENT_DEPTH:
                    raise ValueError("Tool arguments exceed the maximum nesting depth.")
                active_ids.add(id(item))
                stack.append(_make_frame(item))
            else:
                acc.append(_sanitize_leaf(item))  # type: ignore[union-attr]

    return {}


@dataclass(frozen=True)
class AgentConfig:
    model: str
    instructions: str = ""
    tools: tuple[Tool, ...] = ()
    skills: tuple[Skill, ...] = ()


def run_agent(
    provider: ModelProvider,
    config: AgentConfig,
    prompt: str,
    *,
    trace: Trace | None = None,
    max_tool_calls: int = 4,
    timeout: float = 120,
    cancel_event: threading.Event | None = None,
) -> str:
    if type(max_tool_calls) is not int or max_tool_calls < 0:
        raise ValueError("max_tool_calls must be a non-negative integer.")
    if type(timeout) not in (int, float):
        raise ValueError("timeout must be a finite number.")
    if type(timeout) is float and not math.isfinite(timeout):
        raise ValueError("timeout must be a finite number.")
    if timeout > MAX_TIMEOUT_SECONDS:
        raise ValueError(f"timeout must be a finite number <= {MAX_TIMEOUT_SECONDS}.")
    if timeout <= 0:
        raise AgentTimeoutError("The agent run exceeded its time limit.")
    timeout_seconds = float(timeout)

    def log(function: str, detail: str) -> None:
        if trace:
            trace(function, detail)

    deadline = monotonic() + timeout_seconds
    remaining_calls = max_tool_calls
    tools = {tool.name: tool for tool in config.tools}
    if len(tools) != len(config.tools):
        raise ValueError("Tool names must be unique within an agent.")
    system = "\n\n".join(part for part in (
        config.instructions,
        *(f"Skill: {skill.name}\n{skill.instructions}" for skill in config.skills),
    ) if part)
    messages = [Message("system", system)] if system else []
    messages.append(Message("user", prompt))

    def check_cancelled() -> None:
        if cancel_event is not None and cancel_event.is_set():
            raise AgentCancelledError("The agent run was cancelled.")

    def time_left() -> float:
        seconds = min(deadline - monotonic(), timeout_seconds)
        if seconds <= 0:
            raise AgentTimeoutError("The agent run exceeded its time limit.")
        return seconds

    while True:
        check_cancelled()
        request_timeout = time_left()
        log(provider.name, "Requesting a model response.")
        try:
            reply = provider.complete(config.model, tuple(messages), config.tools, timeout=request_timeout)
        except (ModelError, AgentTimeoutError, AgentCancelledError):
            raise
        except Exception as exc:
            raise ModelError("The model provider failed to respond.") from exc
        check_cancelled()
        time_left()
        if type(reply) is not Message:
            raise RuntimeError("The model provider returned an invalid message.")
        try:
            raw_calls = reply.calls
            role = reply.role
            raw_content = reply.content
        except AttributeError as exc:
            raise RuntimeError("The model provider returned an invalid message.") from exc
        if type(raw_calls) not in (tuple, list):
            raise RuntimeError("The model provider returned an invalid message.")
        calls = tuple(raw_calls)
        if any(type(call) is not ToolCall for call in calls):
            raise RuntimeError("The model provider returned an invalid message.")
        try:
            call_fields = tuple((call.name, call.arguments, call.call_id) for call in calls)
        except AttributeError as exc:
            raise RuntimeError("The model provider returned an invalid message.") from exc
        if not all(
            isinstance(name, str) and (call_id is None or isinstance(call_id, str))
            for name, _arguments, call_id in call_fields
        ):
            raise RuntimeError("The model provider returned an invalid message.")
        if type(role) is not str or role != "assistant":
            raise RuntimeError("The model provider returned an invalid message role.")
        if not isinstance(raw_content, str):
            raise RuntimeError("The model provider returned invalid message content.")
        content = _sanitize_utf8(raw_content)
        if not call_fields:
            log(provider.name, "Received the final assistant reply.")
            return content
        if len(call_fields) > remaining_calls:
            raise RuntimeError("The agent reached its tool-call limit.")
        sanitized_names = tuple(_sanitize_utf8(name) for name, _arguments, _call_id in call_fields)
        if any(name not in tools for name in sanitized_names):
            raise RuntimeError("The model requested a tool that is not enabled for this agent.")
        if any(type(arguments) is not dict for _name, arguments, _call_id in call_fields):
            raise RuntimeError("The model returned invalid tool arguments.")
        try:
            sanitized_calls = tuple(
                ToolCall(
                    name,
                    _sanitize_arguments(arguments),
                    _sanitize_utf8(call_id) if call_id is not None else None,
                )
                for name, (_raw_name, arguments, call_id) in zip(sanitized_names, call_fields)
            )
        except Exception as exc:
            raise RuntimeError("The model returned invalid tool arguments.") from exc

        remaining_calls -= len(sanitized_calls)
        messages.append(Message("assistant", content, sanitized_calls))
        for call in sanitized_calls:
            check_cancelled()
            time_left()
            tool = tools[call.name]
            function = f"tool:{tool.name}"
            log(function, "Running an enabled tool.")
            try:
                raw_result = tool.invoke(_sanitize_arguments(call.arguments))
                check_cancelled()
                result = _sanitize_utf8(json.dumps(raw_result, ensure_ascii=False, allow_nan=False))
                if len(result.encode("utf-8")) > MAX_TOOL_RESULT_BYTES:
                    raise ValueError("Tool output exceeds the size limit.")
            except AgentCancelledError:
                raise
            except Exception as exc:
                check_cancelled()
                log(function, "Tool execution failed.")
                raise RuntimeError(f"Tool {tool.name} failed.") from exc
            check_cancelled()
            messages.append(Message("tool", result, tool_name=tool.name, tool_call_id=call.call_id))
            log(function, "Tool result returned to the model.")
