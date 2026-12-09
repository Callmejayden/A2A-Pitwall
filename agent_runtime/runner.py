"""Execute one turn using a provider, instructions, and an explicit tool allowlist."""

from dataclasses import dataclass
import json
from time import monotonic
from typing import Callable

from .contracts import Message, ModelError, ModelProvider, Skill, Tool

Trace = Callable[[str, str], None]
MAX_TOOL_RESULT_BYTES = 16_000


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
) -> str:
    def log(function: str, detail: str) -> None:
        if trace:
            trace(function, detail)

    deadline = monotonic() + timeout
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

    def time_left() -> float:
        seconds = deadline - monotonic()
        if seconds <= 0:
            raise RuntimeError("The agent run exceeded its time limit.")
        return seconds

    while True:
        log(provider.name, "Requesting a model response.")
        request_timeout = time_left()
        try:
            reply = provider.complete(config.model, messages, config.tools, timeout=request_timeout)
        except ModelError:
            raise
        except Exception as exc:
            raise ModelError("The model provider failed to respond.") from exc
        time_left()
        if reply.role != "assistant":
            raise RuntimeError("The model provider returned an invalid message role.")
        if not reply.calls:
            log(provider.name, "Received the final assistant reply.")
            return reply.content
        if len(reply.calls) > remaining_calls:
            raise RuntimeError("The agent reached its tool-call limit.")
        if any(call.name not in tools for call in reply.calls):
            raise RuntimeError("The model requested a tool that is not enabled for this agent.")

        remaining_calls -= len(reply.calls)
        messages.append(reply)
        for call in reply.calls:
            time_left()
            tool = tools[call.name]
            function = f"tool:{tool.name}"
            log(function, "Running an enabled tool.")
            try:
                result = json.dumps(tool.invoke(call.arguments), ensure_ascii=False, allow_nan=False)
                if len(result.encode("utf-8")) > MAX_TOOL_RESULT_BYTES:
                    raise ValueError("Tool output exceeds the size limit.")
            except Exception as exc:
                log(function, "Tool execution failed.")
                raise RuntimeError(f"Tool {tool.name} failed.") from exc
            messages.append(Message("tool", result, tool_name=tool.name, tool_call_id=call.call_id))
            log(function, "Tool result returned to the model.")
