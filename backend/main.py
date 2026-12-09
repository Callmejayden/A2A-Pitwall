"""Compose the local API with a model provider and explicit tool registrations."""

from collections.abc import Callable, Sequence
import re

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from starlette.middleware.trustedhost import TrustedHostMiddleware

from agent_runtime.contracts import ModelProvider, Skill, Tool

from .extensions import DEFAULT_SKILLS, DEFAULT_TOOLS
from .harnesses import create_harness_router
from .integrations.ollama import OllamaProvider
from .models import create_models_router

DEFAULT_ALLOWED_HOSTS: tuple[str, ...] = ("127.0.0.1", "localhost", "[::1]")
_LOOPBACK_ORIGIN_RE = re.compile(
    r"^http://(127\.0\.0\.1|localhost|\[::1\])(?::(\d{1,5}))?\Z",
    re.IGNORECASE,
)


def _is_loopback_origin(origin: str) -> bool:
    match = _LOOPBACK_ORIGIN_RE.fullmatch(origin.strip())
    if not match:
        return False
    port = match.group(2)
    return port is None or 1 <= int(port) <= 65535


def _is_json_content_type(header_value: str | None) -> bool:
    if not header_value:
        return False
    return header_value.split(";", 1)[0].strip().lower() == "application/json"


def create_app(
    provider: ModelProvider | None = None,
    *,
    tools: tuple[Tool, ...] = DEFAULT_TOOLS,
    skills: tuple[Skill, ...] = DEFAULT_SKILLS,
    allowed_hosts: Sequence[str] = DEFAULT_ALLOWED_HOSTS,
    list_models_fn: Callable[[], list[str]] | None = None,
) -> FastAPI:
    app = FastAPI(title="Nodal Harness Bridge", docs_url=None, redoc_url=None, openapi_url=None)

    @app.middleware("http")
    async def enforce_loopback_and_json(request: Request, call_next):
        origin = request.headers.get("origin")
        if origin is not None and not _is_loopback_origin(origin):
            return JSONResponse({"detail": "Cross-origin requests are not allowed."}, status_code=403)
        if request.method in ("PUT", "POST") and not _is_json_content_type(request.headers.get("content-type")):
            return JSONResponse({"detail": "Content-Type must be application/json."}, status_code=415)
        return await call_next(request)

    app.add_middleware(TrustedHostMiddleware, allowed_hosts=list(allowed_hosts))

    app.include_router(create_harness_router(OllamaProvider() if provider is None else provider, tools, skills))
    if list_models_fn is not None:
        app.include_router(create_models_router(list_models_fn))
    elif provider is None:
        app.include_router(create_models_router())

    @app.get("/api/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    return app


app = create_app()
