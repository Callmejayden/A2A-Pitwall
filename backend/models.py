"""Read-only inventory of models installed in local Ollama."""

from collections.abc import Callable

from fastapi import APIRouter, HTTPException
from fastapi.concurrency import run_in_threadpool

from harness.ollama_harness import OllamaTimeoutError, list_models


def create_models_router(list_models_fn: Callable[[], list[str]] = list_models) -> APIRouter:
    router = APIRouter(prefix="/api/ollama")

    @router.get("/models")
    async def installed_models() -> dict[str, list[str]]:
        try:
            return {"models": await run_in_threadpool(list_models_fn)}
        except OllamaTimeoutError as exc:
            raise HTTPException(504, str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(502, str(exc)) from exc

    return router


router = create_models_router()
