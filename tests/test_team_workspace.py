import asyncio
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.routing import Route

from team_workspace.agents import change, create_local, document, invoke, profile, readiness
from team_workspace.library import workflows
from team_workspace.recipes import Recipe


class TeamTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        env = patch.dict(os.environ, NODAL_TEAM_HOME=self.temp.name)
        env.start()
        self.addCleanup(env.stop)

    async def test_current_model_and_real_instruction_file(self):
        root = Path(self.temp.name)
        exe = root / "agent"
        exe.write_text('#!/usr/bin/env python3\nimport sys,json\np=json.load(sys.stdin); print(p["model"],p["instructions"])')
        exe.chmod(0o700)
        md = root / "agent.md"
        md.write_text("Draft")
        profile("cli-a").write_text(json.dumps(dict(adapter="json", executable=str(exe), cwd=str(root),
            instructions=str(md), options=dict(skills={}, tools=[], mcp={}),
            settings=dict(model="first", skills=[], tools=[], mcp=[]))))
        agent = document("cli-a")
        agent = change("cli-a", dict(revision=agent["revision"], instructions="Review"))
        self.assertEqual(md.read_text(), "Review")
        change("cli-a", dict(revision=agent["revision"], settings={**agent["settings"], "model":"next"}))
        self.assertEqual(await invoke("cli-a", "input", self.fail), "next Review")

    def test_new_local_agent_can_select_approved_resources(self):
        root = Path(self.temp.name)
        (root / "brief.md").write_text("Write short briefs.")
        resources = root / "resources.json"
        resources.write_text(json.dumps({
            "skills": {"brief": "brief.md"},
            "mcp": {"reports": {"url": "http://127.0.0.1:8100/mcp"}},
            "tools": ["reports__lookup"],
        }))
        with patch.dict(os.environ, NODAL_OLLAMA_RESOURCES=str(resources)):
            agent = create_local("reviewer", "fixture", "Review the brief.")
        self.assertEqual(agent["options"], {"skills": ["brief"], "mcp": ["reports"], "tools": ["reports__lookup"]})
        self.assertEqual(agent["settings"]["mcp"], [])
        changed = change(agent["name"], {"revision": agent["revision"], "settings": {
            **agent["settings"], "mcp": ["reports"], "skills": ["brief"], "tools": ["reports__lookup"],
        }})
        self.assertEqual(changed["settings"]["tools"], ["reports__lookup"])

    def test_setup_check_reports_missing_resources_and_accepts_default_ollama_tag(self):
        root = Path(self.temp.name)
        instructions = root / "agent.md"
        profile("cli-a").write_text(json.dumps({
            "adapter": "ollama", "instructions": str(instructions),
            "settings": {"model": "local-model", "skills": ["briefing"]},
            "options": {"skills": {"briefing": str(root / "SKILL.md")}},
        }))
        with patch("harness.ollama_harness.list_models", return_value=["local-model:latest"]):
            issues = readiness("cli-a")["issues"]
            self.assertEqual(len(issues), 2)
            self.assertIn("instruction file", issues[0])
            self.assertIn("briefing", issues[1])
            instructions.write_text("Write a brief.")
            (root / "SKILL.md").write_text("Use concise headings.")
            self.assertEqual(readiness("cli-a")["issues"], [])

    async def test_parallel_join_and_fallback(self):
        called = []
        ready = asyncio.Event()

        class Run:
            def emit(self, *args, **kwargs):
                pass

            async def send(self, step, agent, text):
                called.append((agent, text))
                if len(called) == 2:
                    ready.set()
                await asyncio.wait_for(ready.wait(), 1)
                return agent

        recipe = Recipe(task="brief", stages=[{"agents":["one","two"]},
                        {"agents":["unused"],"contains":"missing","otherwise":"coordinator"}])
        self.assertEqual(await recipe.execute(Run()), "coordinator")
        self.assertEqual(called[-1], ("coordinator","one\n\ntwo"))

    def test_shared_save_conflict(self):
        app = FastAPI()
        app.router.routes.append(Route("/library", workflows, methods=["GET","PUT"]))
        with TestClient(app) as client:
            body = dict(name="Release",task="Brief",stages=[{"agents":["writer"]}])
            self.assertEqual(client.put("/library",json=body).status_code,200)
            self.assertEqual(client.put("/library",json=body).status_code,409)
            saved, = client.get("/library").json()
            self.assertEqual(client.put("/library",json=saved).json()["revision"],2)
