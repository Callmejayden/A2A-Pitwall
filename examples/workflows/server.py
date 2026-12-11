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

from team_workspace.agents import catalog, change, create_local, document, invoke, readiness
from team_workspace.recipes import Recipe
from team_workspace.library import workflows

REGISTERED = catalog()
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
        try:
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
        except (httpx.HTTPError, KeyError, IndexError, TypeError, ValueError, RuntimeError):
            self.emit("exchange_error", text=f"{target} did not return a usable reply.", **exchange)
            raise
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
        if self.name in REGISTERED:
            result = await invoke(self.name, message, lambda tool: run.emit("tool", target=self.name, text=tool))
        else:
            result = await respond(self.name, message, lambda target, text: run.send(self.name, target, text))
        await event_queue.enqueue_event(new_agent_text_message(result, context_id=run.id))

    async def cancel(self, context, event_queue):
        raise ValueError("These demos return immediate messages")


def mount_agent(name, description):
    card = AgentCard(name=name, description=description, version="1.0", url=f"{BASE}/agents/{name}/",
                     capabilities=AgentCapabilities(), default_input_modes=["text"], default_output_modes=["text"],
                     skills=[AgentSkill(id=name, name=name, description=description, tags=["demo"])])
    handler = DefaultRequestHandler(Worker(name), InMemoryTaskStore())
    return Mount(f"/{name}", A2AStarletteApplication(agent_card=card, http_handler=handler).build())


agent_app = Starlette(routes=[
    mount_agent(name, description)
    for name, description in (AGENTS | dict.fromkeys(REGISTERED, "Registered team agent")).items()
])


async def register_local(request):
    if request.headers.get("content-type") != "application/json":
        return JSONResponse({"error": "Expected JSON"}, status_code=415)
    try:
        data = await request.json()
        if not isinstance(data, dict) or set(data) != {"name", "model", "instructions"} or not all(
            isinstance(value, str) for value in data.values()
        ):
            raise ValueError("Invalid agent")
        agent = create_local(**data)
    except FileExistsError:
        return JSONResponse({"error": "An agent with that name already exists."}, status_code=409)
    except ValueError:
        return JSONResponse({"error": "Use a lowercase agent name with hyphens, a model tag, and up to 32,000 characters of instructions."}, status_code=400)
    except RuntimeError as error:
        return JSONResponse({"error": str(error)}, status_code=500)
    except OSError:
        return JSONResponse({"error": "The host could not save the new agent."}, status_code=500)
    name = agent["name"]
    agent_app.router.routes.append(mount_agent(name, "Nodal-managed local Ollama agent"))
    REGISTERED[name] = True
    return JSONResponse(agent, status_code=201)


async def check_agent(request):
    name = request.path_params["agent"]
    if name not in REGISTERED:
        return JSONResponse({"error": "Unknown agent"}, status_code=404)
    try:
        return JSONResponse(await asyncio.to_thread(readiness, name))
    except (OSError, ValueError):
        return JSONResponse({"error": "The saved agent registration could not be read."}, status_code=409)


async def team_agents(request):
    name = request.path_params.get("agent")
    if name is None:
        return JSONResponse({"agents": list(REGISTERED), "available": [*AGENTS, *REGISTERED]})
    if name not in REGISTERED:
        return JSONResponse({"error": "Unknown agent"}, status_code=404)
    try:
        if request.method == "GET":
            return JSONResponse(document(name))
        if request.headers.get("content-type") != "application/json":
            return JSONResponse({"error": "Expected JSON"}, status_code=415)
        return JSONResponse(change(name, await request.json()))
    except (ValueError, OSError, TypeError, AttributeError):
        message = ("Could not read agent settings. Use Check saved setup for details." if request.method == "GET"
                   else "Could not save. Reload and check your settings.")
        return JSONResponse({"error": message}, status_code=409)


async def start(request):
    scenario = SCENARIOS.get(request.path_params["name"])
    custom = request.path_params["name"] == "custom"
    if (scenario is None and not custom) or request.headers.get("content-type") != "application/json":
        return JSONResponse({"error": "Unknown workflow or invalid content type"}, status_code=400)

    if request.path_params["name"] == "coordinator":
        topic = request.query_params.get("topic", "fuel")
        if topic not in {"fuel", "pace"}:
            return JSONResponse({"error": "Choose fuel or pace"}, status_code=400)
        scenario = (scenario[0], topic)

    recipe = None
    if custom:
        try:
            recipe = Recipe.model_validate(await request.json())
            if any(a not in AGENTS and a not in REGISTERED for stage in recipe.stages for a in [*stage.agents, stage.otherwise] if a):
                raise ValueError("Unknown agent")
        except ValueError:
            return JSONResponse({"error": "Choose 1–8 steps and registered agents."}, status_code=400)

    async def stream():
        async with httpx.AsyncClient(timeout=55 if custom else 8, trust_env=False) as client:
            run = Run(client)
            active[run.id] = run

            async def execute():
                try:
                    async with asyncio.timeout(180 if custom else 12):
                        result = await recipe.execute(run) if recipe else await run.send("operator", *scenario)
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


app = Starlette(routes=[Route("/api/workflows/team/library", workflows, methods=["GET", "PUT"]),
                        Route("/api/workflows/team/agents", team_agents),
                        Route("/api/workflows/team/agents", register_local, methods=["POST"]),
                        Route("/api/workflows/team/agents/{agent}/readiness", check_agent),
                        Route("/api/workflows/team/agents/{agent}", team_agents, methods=["GET", "PUT"]),
                        Route("/api/workflows/{name}", start, methods=["POST"]),
                        Mount("/agents", app=agent_app)])
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1"])
