"""Harness instance lifecycle and Ollama request traces."""

from dataclasses import dataclass
from hashlib import sha256
from time import monotonic
from uuid import uuid4

from fastapi import APIRouter, HTTPException
from fastapi.concurrency import run_in_threadpool

from harness.ollama_harness import chat

from .schemas import InstanceInfo, InstanceRequest, NodeId, PromptRequest, Trace, TraceStep

router = APIRouter(prefix="/api/harnesses")


@dataclass
class Instance:
    info: InstanceInfo
    system_prompt: str
    trace: Trace | None = None


instances: dict[str, Instance] = {}
running_node: str | None = None


@router.put("/{node_id}")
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
    info = InstanceInfo(
        node_id=node_id,
        model=body.model,
        outgoing=outgoing,
        instructions_digest=sha256(body.instructions.encode("utf-8")).hexdigest(),
    )
    system_prompt = "\n".join(part for part in (
        f"Agent: {agent.name or 'Untitled agent'}",
        f"Role: {agent.role}" if agent.role else "",
        agent.description,
        body.instructions.strip(),
    ) if part)
    instances[node_id] = Instance(info=info, system_prompt=system_prompt)
    return info


def get_instance(node_id: str) -> Instance:
    instance = instances.get(node_id)
    if instance is None:
        raise HTTPException(404, "Create a harness instance for this agent first.")
    return instance


@router.get("/{node_id}")
async def read_instance(node_id: NodeId) -> InstanceInfo:
    return get_instance(node_id).info


@router.delete("/{node_id}", status_code=204)
async def delete_instance(node_id: NodeId) -> None:
    if running_node == node_id:
        raise HTTPException(409, "Wait for the current prompt to finish.")
    instances.pop(node_id, None)


@router.get("/{node_id}/trace", response_model=Trace | None)
async def read_trace(node_id: NodeId) -> Trace | None:
    return get_instance(node_id).trace


@router.post("/{node_id}/prompt")
async def run_prompt(node_id: NodeId, body: PromptRequest) -> dict[str, str]:
    global running_node
    instance = get_instance(node_id)
    if running_node is not None:
        raise HTTPException(409, "Ollama is already handling a prompt from Nodal.")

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
    try:
        step("ollama_harness.chat", "Calling the local Ollama POST /api/chat endpoint.")
        reply = await run_in_threadpool(
            chat, instance.info.model, body.prompt, system=instance.system_prompt,
        )
        step("ollama_harness.chat", "Parsed the assistant reply from Ollama.")
        trace.status = "succeeded"
        trace.http_status = 200
        step("run_prompt", "Returning the reply to the inspector.")
        return {"reply": reply}
    except RuntimeError as exc:
        trace.status = "failed"
        trace.http_status = 502
        step("ollama_harness.chat", str(exc))
        raise HTTPException(502, str(exc)) from exc
    except Exception:
        trace.status = "failed"
        trace.http_status = 500
        step("run_prompt", "The bridge encountered an unexpected error.")
        raise
    finally:
        running_node = None
