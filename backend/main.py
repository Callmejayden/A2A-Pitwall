"""Compose the local API with a model provider and explicit tool registrations."""

from collections.abc import Callable, Sequence
import re
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.datastructures import Headers
from starlette.middleware.trustedhost import TrustedHostMiddleware

from agent_runtime.contracts import ModelProvider, Skill, Tool

from .extensions import DEFAULT_SKILLS, DEFAULT_TOOLS
from .harnesses import create_harness_router
from .integrations.ollama import OllamaProvider
from .models import create_models_router
from .schemas import sanitize_utf8

DEFAULT_ALLOWED_HOSTS: tuple[str, ...] = ("127.0.0.1", "localhost", "[::1]")
_LOOPBACK_ORIGIN_RE = re.compile(
    r"^http://(127\.0\.0\.1|localhost|\[::1\])(?::(\d{1,5}))?\Z",
    re.IGNORECASE | re.ASCII,
)


class LocalTrustedHostMiddleware(TrustedHostMiddleware):
    async def __call__(self, scope, receive, send):
        # Starlette splits Host at the first colon, including inside IPv6 literals.
        if scope["type"] == "http" and "[::1]" in self.allowed_hosts:
            hosts = Headers(scope=scope).getlist("host")
            if len(hosts) == 1 and re.fullmatch(r"\[::1\](?::[0-9]{1,5})?", hosts[0]):
                await self.app(scope, receive, send)
                return
        await super().__call__(scope, receive, send)


def _is_loopback_origin(origin: str) -> bool:
    match = _LOOPBACK_ORIGIN_RE.fullmatch(origin)
    if not match:
        return False
    port = match.group(2)
    return port is None or 1 <= int(port) <= 65535


def _is_json_content_type(header_value: str | None) -> bool:
    if not header_value:
        return False
    return header_value.split(";", 1)[0].strip().lower() == "application/json"


def _sanitize_error_value(value: Any) -> str:
    if isinstance(value, (str, bytes)):
        return sanitize_utf8(value)
    try:
        text = str(value)
    except Exception:
        return "Invalid request."
    return sanitize_utf8(text)


def _sanitize_validation_errors(errors: Sequence[Any]) -> list[dict[str, Any]]:
    sanitized: list[dict[str, Any]] = []
    for error in errors:
        if not isinstance(error, dict):
            sanitized.append({"msg": _sanitize_error_value(error)})
            continue
        entry: dict[str, Any] = {}
        error_type = error.get("type")
        if error_type is not None:
            entry["type"] = _sanitize_error_value(error_type)
        raw_loc = error.get("loc")
        if isinstance(raw_loc, (list, tuple)):
            entry["loc"] = [
                item
                if isinstance(item, int) and not isinstance(item, bool)
                else _sanitize_error_value(item)
                for item in raw_loc
            ]
        else:
            entry["loc"] = []
        entry["msg"] = _sanitize_error_value(error.get("msg", "Invalid request."))
        sanitized.append(entry)
    return sanitized


def create_app(
    provider: ModelProvider | None = None,
    *,
    tools: tuple[Tool, ...] = DEFAULT_TOOLS,
    skills: tuple[Skill, ...] = DEFAULT_SKILLS,
    allowed_hosts: Sequence[str] = DEFAULT_ALLOWED_HOSTS,
    list_models_fn: Callable[[], list[str]] | None = None,
) -> FastAPI:
    app = FastAPI(title="Nodal Harness Bridge", docs_url=None, redoc_url=None, openapi_url=None)

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(_request: Request, exc: RequestValidationError) -> JSONResponse:
        return JSONResponse(status_code=422, content={"detail": _sanitize_validation_errors(exc.errors())})

    @app.middleware("http")
    async def enforce_loopback_and_json(request: Request, call_next):
        hosts = request.headers.getlist("host")
        if len(hosts) > 1:
            return JSONResponse(status_code=400, content={"detail": "Invalid host header."})
        origins = request.headers.getlist("origin")
        if origins and (len(origins) > 1 or not _is_loopback_origin(origins[0])):
            return JSONResponse({"detail": "Cross-origin requests are not allowed."}, status_code=403)
        if request.method in ("PUT", "POST"):
            content_types = request.headers.getlist("content-type")
            if len(content_types) != 1 or not _is_json_content_type(content_types[0]):
                return JSONResponse({"detail": "Content-Type must be application/json."}, status_code=415)
        return await call_next(request)

    app.add_middleware(LocalTrustedHostMiddleware, allowed_hosts=list(allowed_hosts))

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
