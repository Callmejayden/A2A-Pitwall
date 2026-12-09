"""Read-only inventory of models installed in local Ollama."""

from fastapi import APIRouter, HTTPException
from fastapi.concurrency import run_in_threadpool

from harness.ollama_harness import list_models

router = APIRouter(prefix="/api/ollama")


@router.get("/models")
async def installed_models() -> dict[str, list[str]]:
    try:
        return {"models": await run_in_threadpool(list_models)}
    except RuntimeError as exc:
        raise HTTPException(502, str(exc)) from exc
