"""Shared named workflows with optimistic concurrency on a single local host."""
from contextlib import closing
import sqlite3

from pydantic import BaseModel, Field
from starlette.responses import JSONResponse

from .agents import home
from .recipes import Recipe


class SavedWorkflow(Recipe):
    name: str = Field(min_length=1, max_length=100)
    revision: int = Field(default=0, ge=0)


async def workflows(request):
    home().mkdir(mode=0o700, parents=True, exist_ok=True)
    with closing(sqlite3.connect(home() / "workflows.sqlite3")) as db, db:
        db.execute("CREATE TABLE IF NOT EXISTS workflows(name TEXT PRIMARY KEY, document TEXT NOT NULL)")
        if request.method == "GET":
            return JSONResponse([SavedWorkflow.model_validate_json(row[0]).model_dump()
                                 for row in db.execute("SELECT document FROM workflows ORDER BY name")])
        if request.headers.get("content-type") != "application/json":
            return JSONResponse({"error": "Expected JSON"}, status_code=415)
        try:
            item = SavedWorkflow.model_validate(await request.json())
        except ValueError:
            return JSONResponse({"error": "Check the workflow name, task and steps."}, status_code=400)
        db.execute("BEGIN IMMEDIATE")
        old = db.execute("SELECT document FROM workflows WHERE name=?", (item.name,)).fetchone()
        revision = SavedWorkflow.model_validate_json(old[0]).revision if old else 0
        if item.revision != revision:
            return JSONResponse({"error": "Another version exists. Reopen it or save with a different name."}, status_code=409)
        item.revision += 1
        db.execute("INSERT OR REPLACE INTO workflows VALUES (?,?)", (item.name, item.model_dump_json()))
        return JSONResponse(item.model_dump())
