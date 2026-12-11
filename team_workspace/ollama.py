"""Apply the selected MCP tools to one local Ollama conversation."""
import asyncio
from contextlib import AsyncExitStack

from harness.ollama_harness import chat_message


async def answer(model, instructions, prompt, servers, allowed_tools, notify):
    from mcp import ClientSession
    from mcp.client.streamable_http import streamablehttp_client

    messages = [{"role": "system", "content": instructions}, {"role": "user", "content": prompt}]
    definitions = []
    actions = {}
    async with AsyncExitStack() as stack:
        for alias, config in servers.items():
            streams = await stack.enter_async_context(streamablehttp_client(config["url"]))
            session = await stack.enter_async_context(ClientSession(*streams[:2]))
            await session.initialize()
            for tool in (await session.list_tools()).tools:
                name = f"{alias}__{tool.name}"
                if name in allowed_tools:
                    actions[name] = (session, tool.name)
                    definitions.append({"type": "function", "function": {"name": name,
                                        "description": tool.description or "", "parameters": tool.inputSchema}})
        for _ in range(5):
            reply = await asyncio.to_thread(chat_message, model, messages, tools=definitions, timeout=40)
            messages.append(reply)
            calls = reply.get("tool_calls", [])
            if not calls:
                if not reply.get("content"):
                    raise ValueError("Model returned an empty reply")
                return reply["content"]
            if not isinstance(calls, list) or len(calls) > 4:
                raise ValueError("Model returned an invalid tool-call batch")
            batch = []
            for call in calls:
                function = call.get("function") if isinstance(call, dict) else None
                if (not isinstance(function, dict) or not isinstance(function.get("name"), str)
                        or function["name"] not in actions or not isinstance(function.get("arguments"), dict)):
                    raise ValueError("Model requested an invalid or unselected tool")
                batch.append(function)
            for function in batch:
                session, name = actions[function["name"]]
                notify(function["name"])
                result = await session.call_tool(name, arguments=function["arguments"])
                if result.isError:
                    raise ValueError("MCP tool failed")
                messages.append({"role": "tool", "tool_name": function["name"],
                                 "content": result.model_dump_json()[:16000]})
    raise ValueError("Tool round limit reached")
