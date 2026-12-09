"""Compose the local API with a model provider and explicit tool registrations."""

from fastapi import FastAPI

from agent_runtime.contracts import ModelProvider, Skill, Tool

from .extensions import DEFAULT_SKILLS, DEFAULT_TOOLS
from .harnesses import create_harness_router
from .integrations.ollama import OllamaProvider
from .models import router as models_router


def create_app(
    provider: ModelProvider | None = None,
    *,
    tools: tuple[Tool, ...] = DEFAULT_TOOLS,
    skills: tuple[Skill, ...] = DEFAULT_SKILLS,
) -> FastAPI:
    app = FastAPI(title="Nodal Harness Bridge", docs_url=None, redoc_url=None, openapi_url=None)
    app.include_router(create_harness_router(OllamaProvider() if provider is None else provider, tools, skills))
    app.include_router(models_router)

    @app.get("/api/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    return app


app = create_app()
