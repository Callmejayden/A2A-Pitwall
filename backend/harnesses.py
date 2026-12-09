"""HTTP adapter for agent configuration, execution, and traces."""

from asyncio import get_running_loop
from dataclasses import dataclass
from hashlib import sha256
from time import monotonic
from uuid import uuid4

from fastapi import APIRouter, HTTPException
from fastapi.concurrency import run_in_threadpool

from agent_runtime.contracts import ModelProvider, Skill, Tool
from agent_runtime.runner import AgentConfig, run_agent

from .schemas import InstanceInfo, InstanceRequest, NodeId, PromptRequest, Trace, TraceStep


@dataclass
class Instance:
    info: InstanceInfo
    config: AgentConfig
    trace: Trace | None = None


def create_harness_router(
    provider: ModelProvider, tools: tuple[Tool, ...], skills: tuple[Skill, ...],
) -> APIRouter:
    router = APIRouter(prefix="/api")
    available_tools = {tool.name: tool for tool in tools}
    available_skills = {skill.name: skill for skill in skills}
    if len(available_tools) != len(tools) or len(available_skills) != len(skills):
        raise ValueError("Registered tool names and skill names must be unique.")

    @router.get("/extensions")
    async def list_extensions() -> dict[str, list[dict[str, str]]]:
        return {
            "tools": [{"name": tool.name, "description": tool.description} for tool in tools],
            "skills": [{"name": skill.name, "description": skill.description} for skill in skills],
        }

    instances: dict[str, Instance] = {}
    running_node: str | None = None

    @router.put("/harnesses/{node_id}")
    async def configure_instance(node_id: NodeId, body: InstanceRequest) -> InstanceInfo:
        if running_node == node_id:
            raise HTTPException(409, "Wait for the current prompt to finish.")

        agents = {agent.id: agent for agent in body.graph.nodes}
        if len(agents) != len(body.graph.nodes):
            raise HTTPException(422, "Graph contains duplicate agent IDs.")
        if any(edge.source not in agents or edge.target not in agents for edge in body.graph.edges):
            raise HTTPException(422, "Graph contains a connection to a missing agent.")

        agent = agents.get(node_id)
        if agent is None:
            raise HTTPException(422, "The selected agent is missing from the graph.")

        outgoing = [
            agents[edge.target].name or "Untitled agent"
            for edge in body.graph.edges
            if edge.source == node_id
        ]
        previous = instances.get(node_id)
        previous_tools, previous_skills = (previous.info.tools, previous.info.skills) if previous else ([], [])
        tool_names = list(dict.fromkeys(previous_tools if body.tools is None else body.tools))
        skill_names = list(dict.fromkeys(previous_skills if body.skills is None else body.skills))
        if set(tool_names) - available_tools.keys() or set(skill_names) - available_skills.keys():
            raise HTTPException(422, "Choose tools and skills registered in /api/extensions.")

        info = InstanceInfo(
            node_id=node_id,
            model=body.model,
            outgoing=outgoing,
            instructions_digest=sha256(body.instructions.encode("utf-8")).hexdigest(),
            tools=tool_names,
            skills=skill_names,
        )
        system_prompt = "\n".join(part for part in (
            f"Agent: {agent.name or 'Untitled agent'}",
            f"Role: {agent.role}" if agent.role else "",
            agent.description,
            body.instructions.strip(),
        ) if part)
        config = AgentConfig(
            model=body.model,
            instructions=system_prompt,
            tools=tuple(available_tools[name] for name in tool_names),
            skills=tuple(available_skills[name] for name in skill_names),
        )
        instances[node_id] = Instance(info=info, config=config)
        return info

    def get_instance(node_id: str) -> Instance:
        instance = instances.get(node_id)
        if instance is None:
            raise HTTPException(404, "Create a harness instance for this agent first.")
        return instance

    @router.get("/harnesses/{node_id}")
    async def read_instance(node_id: NodeId) -> InstanceInfo:
        return get_instance(node_id).info


    @router.delete("/harnesses/{node_id}", status_code=204)
    async def delete_instance(node_id: NodeId) -> None:
        if running_node == node_id:
            raise HTTPException(409, "Wait for the current prompt to finish.")
        instances.pop(node_id, None)


    @router.get("/harnesses/{node_id}/trace", response_model=Trace | None)
    async def read_trace(node_id: NodeId) -> Trace | None:
        return get_instance(node_id).trace


    @router.post("/harnesses/{node_id}/prompt")
    async def run_prompt(node_id: NodeId, body: PromptRequest) -> dict[str, str]:
        nonlocal running_node
        instance = get_instance(node_id)
        if running_node is not None:
            raise HTTPException(409, "Nodal is already handling a prompt.")

        running_node = node_id
        started = monotonic()
        trace = Trace(request_id=body.request_id or uuid4(), steps=[])
        instance.trace = trace

        def step(function: str, detail: str) -> None:
            trace.steps.append(TraceStep(
                elapsed_ms=round((monotonic() - started) * 1000),
                function=function,
                detail=detail,
            ))

        step("run_prompt", "Validated the prompt and resolved the agent instance.")
        loop = get_running_loop()

        def runtime_step(function: str, detail: str) -> None:
            loop.call_soon_threadsafe(step, function, detail)

        try:
            reply = await run_in_threadpool(run_agent, provider, instance.config, body.prompt, trace=runtime_step)
            trace.status = "succeeded"
            trace.http_status = 200
            step("run_prompt", "Returning the reply to the inspector.")
            return {"reply": reply}
        except RuntimeError as exc:
            trace.status = "failed"
            trace.http_status = 502
            step("run_agent", str(exc))
            raise HTTPException(502, str(exc)) from exc
        except Exception:
            trace.status = "failed"
            trace.http_status = 500
            step("run_prompt", "The bridge encountered an unexpected error.")
            raise
        finally:
            running_node = None

    return router
