"""Validated request and response shapes for the local harness API."""

import re
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, Field, StringConstraints

NODE_ID_PATTERN = r"^[a-zA-Z0-9_-]{1,100}$"
EXTENSION_NAME_PATTERN = r"^[a-zA-Z0-9_-]{1,100}$"
MODEL_TAG_PATTERN = r"^[a-zA-Z0-9][a-zA-Z0-9_.:/-]{0,199}$"

_EXTENSION_NAME_RE = re.compile(EXTENSION_NAME_PATTERN)

NodeId = Annotated[str, StringConstraints(pattern=NODE_ID_PATTERN)]
ExtensionName = Annotated[str, StringConstraints(pattern=EXTENSION_NAME_PATTERN)]
Name = Annotated[str, StringConstraints(strip_whitespace=True, max_length=150)]
ModelTag = Annotated[
    str,
    StringConstraints(strip_whitespace=True, pattern=MODEL_TAG_PATTERN),
]


def is_valid_extension_name(value: str) -> bool:
    return isinstance(value, str) and bool(_EXTENSION_NAME_RE.fullmatch(value))


def sanitize_utf8(value: str | bytes) -> str:
    if isinstance(value, bytes):
        return bytes.decode(value, "utf-8", errors="replace")
    return str.encode(value, "utf-8", errors="replace").decode("utf-8")


def safe_error_detail(exc: BaseException, fallback: str) -> str:
    try:
        text = str(exc)
    except Exception:
        return sanitize_utf8(fallback)
    return sanitize_utf8(text) or sanitize_utf8(fallback)


class Agent(BaseModel, extra="forbid"):
    id: NodeId
    name: Name
    role: Name
    description: Annotated[str, StringConstraints(max_length=2000)]


class Link(BaseModel, extra="forbid"):
    source: NodeId
    target: NodeId


class Graph(BaseModel, extra="forbid"):
    nodes: list[Agent] = Field(max_length=200)
    edges: list[Link] = Field(max_length=1000)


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
    status: Literal["running", "succeeded", "failed"] = "running"
    http_status: int | None = None
    steps: list[TraceStep]
