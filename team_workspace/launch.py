"""Serve the built interface, workflow host, and local model bridge on one port."""

from pathlib import Path

import uvicorn
from starlette.applications import Starlette
from starlette.routing import Mount
from starlette.staticfiles import StaticFiles

from backend.main import app as bridge
from examples.workflows.server import app as workflows

BUILD = Path(__file__).resolve().parents[1] / "frontend" / "dist"


def create_app():
    if not (BUILD / "team.html").is_file():
        raise SystemExit("The interface has not been built. Run npm --prefix frontend ci and npm --prefix frontend run build.")

    static = Mount("/", app=StaticFiles(directory=BUILD, html=True))
    workspace = Starlette(routes=[*workflows.routes, static], middleware=workflows.user_middleware)

    async def app(scope, receive, send):
        path = scope.get("path", "")
        service = bridge if path.startswith("/api/") and not path.startswith("/api/workflows/") else workspace
        await service(scope, receive, send)

    return app


if __name__ == "__main__":
    app = create_app()
    print("Open http://127.0.0.1:8011/team.html in your browser.", flush=True)
    uvicorn.run(app, host="127.0.0.1", port=8011)
