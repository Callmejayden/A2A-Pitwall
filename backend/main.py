"""Application entry point for the local Nodal bridge."""

from fastapi import FastAPI

from .harnesses import router

app = FastAPI(title="Nodal Harness Bridge", docs_url=None, redoc_url=None, openapi_url=None)
app.include_router(router)


@app.get("/api/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}
