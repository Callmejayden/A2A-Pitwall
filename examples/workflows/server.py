"""Local, single-worker A2A demo host with a run-scoped live event stream."""

import asyncio
import json
from time import monotonic
from uuid import uuid4

import httpx
from a2a.server.agent_execution import AgentExecutor
from a2a.server.apps import A2AStarletteApplication
from a2a.server.request_handlers import DefaultRequestHandler
from a2a.server.tasks import InMemoryTaskStore
from a2a.types import AgentCapabilities, AgentCard, AgentSkill
from a2a.utils import new_agent_text_message
from starlette.applications import Starlette
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.responses import JSONResponse, StreamingResponse
from starlette.routing import Mount, Route

from .scenarios import AGENTS, SCENARIOS, respond

BASE = "http://127.0.0.1:8011"
active = {}


class Run:
    def __init__(self, client):
        self.id = uuid4().hex
        self.client = client
        self.started = monotonic()
        self.events = asyncio.Queue()

    def emit(self, kind, **details):
        self.events.put_nowait(dict(kind=kind, ms=round((monotonic() - self.started) * 1000), **details))

    async def send(self, sender, target, text):
        request_id = uuid4().hex
        exchange = dict(sender=sender, target=target, requestId=request_id)
        self.emit("send", text=text, **exchange)
        response = await self.client.post(f"{BASE}/agents/{target}/", json={
            "jsonrpc": "2.0", "method": "message/send", "id": request_id,
            "params": {"message": {"kind": "message", "role": "user", "messageId": request_id,
                                   "contextId": self.id, "parts": [{"kind": "text", "text": text}]}},
        })
        response.raise_for_status()
        payload = response.json()
        if "error" in payload or payload.get("id") != request_id:
            raise RuntimeError(f"{target} could not complete the exchange")
        reply = payload["result"]["parts"][0]["text"]
        self.emit("reply", text=reply, **exchange)
        return reply


class Worker(AgentExecutor):
    def __init__(self, name):
        self.name = name

    async def execute(self, context, event_queue):
        run = active.get(context.context_id)
        if run is None:
            raise ValueError("Start a workflow to create a run context")
        message = context.get_user_input()
        run.emit("receive", target=self.name, text=message, requestId=context.message.message_id)
        result = await respond(self.name, message, lambda target, text: run.send(self.name, target, text))
        await event_queue.enqueue_event(new_agent_text_message(result, context_id=run.id))

    async def cancel(self, context, event_queue):
        raise ValueError("These demos return immediate messages")


def mount_agent(name, description):
    card = AgentCard(name=name, description=description, version="1.0", url=f"{BASE}/agents/{name}/",
                     capabilities=AgentCapabilities(), default_input_modes=["text"], default_output_modes=["text"],
                     skills=[AgentSkill(id=name, name=name, description=description, tags=["demo"])])
    handler = DefaultRequestHandler(Worker(name), InMemoryTaskStore())
    return Mount(f"/agents/{name}", A2AStarletteApplication(agent_card=card, http_handler=handler).build())


async def start(request):
    scenario = SCENARIOS.get(request.path_params["name"])
    if scenario is None or request.headers.get("content-type") != "application/json":
        return JSONResponse({"error": "Unknown workflow or invalid content type"}, status_code=400)

    if request.path_params["name"] == "coordinator":
        topic = request.query_params.get("topic", "fuel")
        if topic not in {"fuel", "pace"}:
            return JSONResponse({"error": "Choose fuel or pace"}, status_code=400)
        scenario = (scenario[0], topic)

    async def stream():
        async with httpx.AsyncClient(timeout=8, trust_env=False) as client:
            run = Run(client)
            active[run.id] = run

            async def execute():
                try:
                    async with asyncio.timeout(12):
                        result = await run.send("operator", *scenario)
                    run.emit("complete", text=result)
                except Exception as exc:
                    run.emit("failed", text=f"Workflow failed ({type(exc).__name__}).")
            task = asyncio.create_task(execute())
            try:
                while True:
                    event = await run.events.get()
                    yield json.dumps(event) + "\n"
                    if event["kind"] in {"complete", "failed"}:
                        break
            finally:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
                active.pop(run.id, None)
    return StreamingResponse(stream(), media_type="application/x-ndjson")


app = Starlette(routes=[Route("/api/workflows/{name}", start, methods=["POST"]),
                        *(mount_agent(name, description) for name, description in AGENTS.items())])
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1"])
