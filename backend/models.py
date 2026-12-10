"""Read-only inventory of models installed in local Ollama."""

from collections.abc import Callable
import logging

from fastapi import APIRouter, HTTPException
from fastapi.concurrency import run_in_threadpool

from harness.ollama_harness import OllamaTimeoutError, list_models

from .schemas import safe_error_detail, sanitize_utf8

logger = logging.getLogger(__name__)


def create_models_router(list_models_fn: Callable[[], list[str]] = list_models) -> APIRouter:
    router = APIRouter(prefix="/api/ollama")

    @router.get("/models")
    async def installed_models() -> dict[str, list[str]]:
        try:
            models = await run_in_threadpool(list_models_fn)
            return {"models": [sanitize_utf8(model) for model in models]}
        except OllamaTimeoutError as exc:
            raise HTTPException(
                504, safe_error_detail(exc, "Ollama did not respond within the request time limit."),
            ) from exc
        except RuntimeError as exc:
            raise HTTPException(502, safe_error_detail(exc, "Failed to list Ollama models.")) from exc
        except Exception as exc:
            logger.exception("Failed to list Ollama models.")
            raise HTTPException(500, "The bridge encountered an unexpected error.") from exc

    return router


router = create_models_router()
