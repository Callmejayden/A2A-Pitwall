"""Validated request and response shapes for the local harness API."""

from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, Field, StringConstraints

NodeId = Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9_-]{1,100}$")]
ExtensionName = Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9_-]{1,100}$")]
Name = Annotated[str, StringConstraints(strip_whitespace=True, max_length=150)]
ModelTag = Annotated[
    str,
    StringConstraints(strip_whitespace=True, pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.:/-]{0,199}$"),
]


class Agent(BaseModel, extra="forbid"):
    id: NodeId
    name: Name
    role: Name
    description: Annotated[str, StringConstraints(max_length=2000)]


class Link(BaseModel, extra="forbid"):
    source: NodeId
    target: NodeId


class Graph(BaseModel, extra="forbid"):
    nodes: list[Agent]
    edges: list[Link]


class InstanceRequest(BaseModel, extra="forbid"):
    model: ModelTag
    graph: Graph
    instructions: Annotated[str, StringConstraints(max_length=8000)] = ""
    tools: list[ExtensionName] | None = Field(default=None, max_length=32)
    skills: list[ExtensionName] | None = Field(default=None, max_length=32)


class PromptRequest(BaseModel, extra="forbid"):
    request_id: UUID | None = None
    prompt: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=8000)]


class InstanceInfo(BaseModel):
    node_id: NodeId
    model: ModelTag
    outgoing: list[str]
    instructions_digest: str
    tools: list[ExtensionName]
    skills: list[ExtensionName]


class TraceStep(BaseModel):
    elapsed_ms: int
    function: str
    detail: str


class Trace(BaseModel):
    request_id: UUID
    status: str = "running"
    http_status: int | None = None
    steps: list[TraceStep]
