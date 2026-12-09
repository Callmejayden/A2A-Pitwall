import asyncio
import json
import threading
import unittest
from unittest.mock import Mock, patch

from agent_runtime.contracts import AgentTimeoutError, Message, ModelError, Skill, Tool, ToolCall
from backend import harnesses as harnesses_module
from backend.main import create_app
from harness.ollama_harness import OllamaTimeoutError


class _ASGIResponse:
    def __init__(self, status_code: int, headers: dict[str, str], body: bytes):
        self.status_code = status_code
        self.headers = headers
        self.body = body

    def json(self):
        return json.loads(self.body.decode("utf-8"))


async def asgi_request(
    app,
    method: str,
    path: str,
    *,
    json_body=None,
    raw_body: bytes | None = None,
    headers: dict[str, str] | None = None,
    host: str = "127.0.0.1:8010",
) -> _ASGIResponse:
    req_headers: dict[str, str] = {"host": host}
    if json_body is not None:
        raw_body = json.dumps(json_body).encode("utf-8")
        req_headers["content-type"] = "application/json"
    if headers:
        for key, value in headers.items():
            if value is None:
                req_headers.pop(key.lower(), None)
            else:
                req_headers[key.lower()] = value

    body_bytes = raw_body or b""
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method.upper(),
        "scheme": "http",
        "path": path,
        "raw_path": path.encode("ascii"),
        "query_string": b"",
        "headers": [(k.encode("latin-1"), v.encode("latin-1")) for k, v in req_headers.items()],
        "client": ("127.0.0.1", 50000),
        "server": ("127.0.0.1", 8010),
    }

    sent_body = False

    async def receive():
        nonlocal sent_body
        if not sent_body:
            sent_body = True
            return {"type": "http.request", "body": body_bytes, "more_body": False}
        return {"type": "http.disconnect"}

    status_code = 0
    response_headers: dict[str, str] = {}
    chunks: list[bytes] = []

    async def send(message):
        nonlocal status_code
        if message["type"] == "http.response.start":
            status_code = message["status"]
            for k, v in message.get("headers", []):
                response_headers[k.decode("latin-1").lower()] = v.decode("latin-1")
        elif message["type"] == "http.response.body":
            chunks.append(message.get("body", b""))

    await app(scope, receive, send)
    return _ASGIResponse(status_code, response_headers, b"".join(chunks))


def _sample_graph(node_id: str = "agent-1", extra_nodes=(), edges=()):
    return {
        "nodes": [
            {"id": node_id, "name": "Primary", "role": "Analyst", "description": "Inspects input."},
            *extra_nodes,
        ],
        "edges": list(edges),
    }


class BackendApiTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.provider = Mock(name="provider")
        self.provider.name = "fake-provider"
        self.provider.complete.return_value = Message("assistant", "All clear.")
        self.app = create_app(provider=self.provider)

    async def test_health_and_extensions_and_provider_scoped_models_route(self):
        health = await asgi_request(self.app, "GET", "/api/health")
        self.assertEqual(health.status_code, 200)
        self.assertEqual(health.json(), {"status": "ok"})

        ext = await asgi_request(self.app, "GET", "/api/extensions")
        self.assertEqual(ext.status_code, 200)
        self.assertEqual([t["name"] for t in ext.json()["tools"]], ["text_stats"])
        self.assertEqual([s["name"] for s in ext.json()["skills"]], ["concise-response"])

        # Custom provider should NOT mount /api/ollama/models by default.
        models_absent = await asgi_request(self.app, "GET", "/api/ollama/models")
        self.assertEqual(models_absent.status_code, 404)

        # Default create_app() (provider=None) mounts /api/ollama/models.
        default_app = create_app()
        with patch("harness.ollama_harness._OPENER.open", side_effect=OSError("offline")):
            default_models = await asgi_request(default_app, "GET", "/api/ollama/models")
        self.assertEqual(default_models.status_code, 502)

        # Explicit list_models_fn mounts /api/ollama/models and maps errors cleanly.
        app_with_models = create_app(provider=self.provider, list_models_fn=lambda: ["llama3.2:latest"])
        res = await asgi_request(app_with_models, "GET", "/api/ollama/models")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json(), {"models": ["llama3.2:latest"]})

        app_timeout = create_app(
            provider=self.provider,
            list_models_fn=Mock(side_effect=OllamaTimeoutError("Timed out.")),
        )
        res_504 = await asgi_request(app_timeout, "GET", "/api/ollama/models")
        self.assertEqual(res_504.status_code, 504)

        app_fail = create_app(
            provider=self.provider,
            list_models_fn=Mock(side_effect=RuntimeError("Ollama down.")),
        )
        res_502 = await asgi_request(app_fail, "GET", "/api/ollama/models")
        self.assertEqual(res_502.status_code, 502)

    async def test_invalid_registered_extension_names_rejected_at_creation(self):
        bad_tool = Tool("bad name!", "Invalid", {"type": "object"}, lambda a: a)
        with self.assertRaisesRegex(ValueError, "ExtensionName"):
            create_app(provider=self.provider, tools=(bad_tool,))

        bad_skill = Skill("bad/skill", "Invalid", "Do X.")
        with self.assertRaisesRegex(ValueError, "ExtensionName"):
            create_app(provider=self.provider, skills=(bad_skill,))

    async def test_host_origin_and_content_type_guards(self):
        # Allowed loopback hosts
        for host in ("127.0.0.1", "127.0.0.1:8010", "localhost", "localhost:5173", "[::1]", "[::1]:8010"):
            res = await asgi_request(self.app, "GET", "/api/health", host=host)
            self.assertEqual(res.status_code, 200, f"Expected 200 for host {host}")

        # Rejected non-loopback host
        bad_host = await asgi_request(self.app, "GET", "/api/health", host="evil.example.com")
        self.assertEqual(bad_host.status_code, 400)

        # Allowed loopback origins
        for origin in (
            "http://127.0.0.1",
            "http://127.0.0.1:5173",
            "http://localhost",
            "http://localhost:5173",
            "http://[::1]",
            "http://[::1]:5173",
        ):
            res = await asgi_request(self.app, "GET", "/api/health", headers={"Origin": origin})
            self.assertEqual(res.status_code, 200, f"Expected 200 for origin {origin}")

        # Rejected origins
        for origin in (
            "http://evil.com",
            "https://localhost:5173",
            "http://localhost.evil.com",
            "http://127.0.0.1@evil.com",
            "null",
            "",
        ):
            res = await asgi_request(self.app, "GET", "/api/health", headers={"Origin": origin})
            self.assertEqual(res.status_code, 403, f"Expected 403 for origin {origin!r}")
            self.assertEqual(res.json(), {"detail": "Cross-origin requests are not allowed."})

        # Rejected Content-Type on PUT / POST
        res_put = await asgi_request(
            self.app,
            "PUT",
            "/api/harnesses/agent-1",
            raw_body=b"{}",
            headers={"Content-Type": "text/plain"},
        )
        self.assertEqual(res_put.status_code, 415)
        self.assertEqual(res_put.json(), {"detail": "Content-Type must be application/json."})

        res_post = await asgi_request(
            self.app,
            "POST",
            "/api/harnesses/agent-1/prompt",
            raw_body=b"{}",
        )
        self.assertEqual(res_post.status_code, 415)

        # Charset parameter on application/json is accepted
        res_charset = await asgi_request(
            self.app,
            "PUT",
            "/api/harnesses/agent-1",
            raw_body=json.dumps({"model": "demo", "graph": _sample_graph()}).encode("utf-8"),
            headers={"Content-Type": "application/json; charset=utf-8"},
        )
        self.assertEqual(res_charset.status_code, 200)

    async def test_crud_dedup_outgoing_and_validation_errors(self):
        missing = await asgi_request(self.app, "GET", "/api/harnesses/missing")
        self.assertEqual(missing.status_code, 404)

        graph = _sample_graph(
            extra_nodes=[
                {"id": "b", "name": "Beta", "role": "", "description": ""},
                {"id": "c", "name": "Gamma", "role": "", "description": ""},
            ],
            edges=[
                {"source": "agent-1", "target": "c"},
                {"source": "agent-1", "target": "b"},
                {"source": "agent-1", "target": "c"},
            ],
        )
        put = await asgi_request(
            self.app,
            "PUT",
            "/api/harnesses/agent-1",
            json_body={"model": "demo", "graph": graph, "tools": ["text_stats"], "skills": ["concise-response"]},
        )
        self.assertEqual(put.status_code, 200)
        body = put.json()
        self.assertEqual(body["outgoing"], ["Gamma", "Beta"])
        self.assertEqual(body["tools"], ["text_stats"])
        self.assertEqual(body["skills"], ["concise-response"])

        fetched = await asgi_request(self.app, "GET", "/api/harnesses/agent-1")
        self.assertEqual(fetched.status_code, 200)
        self.assertEqual(fetched.json(), body)

        # Omitting tools/skills retains prior selection; passing [] clears it.
        retain = await asgi_request(
            self.app, "PUT", "/api/harnesses/agent-1", json_body={"model": "demo", "graph": graph},
        )
        self.assertEqual(retain.json()["tools"], ["text_stats"])
        cleared = await asgi_request(
            self.app, "PUT", "/api/harnesses/agent-1", json_body={"model": "demo", "graph": graph, "tools": []},
        )
        self.assertEqual(cleared.json()["tools"], [])

        # Delete then verify 404.
        deleted = await asgi_request(self.app, "DELETE", "/api/harnesses/agent-1")
        self.assertEqual(deleted.status_code, 204)
        after_delete = await asgi_request(self.app, "GET", "/api/harnesses/agent-1")
        self.assertEqual(after_delete.status_code, 404)

        # 422 validation errors (including graph bounds).
        too_many_nodes = {
            "nodes": [{"id": f"n{i}", "name": f"N{i}", "role": "", "description": ""} for i in range(201)],
            "edges": [],
        }
        res_nodes = await asgi_request(
            self.app, "PUT", "/api/harnesses/n0", json_body={"model": "demo", "graph": too_many_nodes},
        )
        self.assertEqual(res_nodes.status_code, 422)

        too_many_edges = {
            "nodes": [{"id": "n0", "name": "N0", "role": "", "description": ""}],
            "edges": [{"source": "n0", "target": "n0"} for _ in range(1001)],
        }
        res_edges = await asgi_request(
            self.app, "PUT", "/api/harnesses/n0", json_body={"model": "demo", "graph": too_many_edges},
        )
        self.assertEqual(res_edges.status_code, 422)

    async def test_prompt_executes_text_stats_tool_and_records_metadata_trace(self):
        self.provider.complete.side_effect = [
            Message("assistant", "", (ToolCall("text_stats", {"text": "Ready for review."}, "c1"),)),
            Message("assistant", "3 words and 17 characters."),
        ]
        put = await asgi_request(
            self.app,
            "PUT",
            "/api/harnesses/agent-1",
            json_body={
                "model": "demo",
                "graph": _sample_graph(),
                "tools": ["text_stats"],
                "skills": ["concise-response"],
            },
        )
        self.assertEqual(put.status_code, 200)

        prompt_res = await asgi_request(
            self.app,
            "POST",
            "/api/harnesses/agent-1/prompt",
            json_body={"prompt": "Count words in: Ready for review."},
        )
        self.assertEqual(prompt_res.status_code, 200)
        self.assertEqual(prompt_res.json(), {"reply": "3 words and 17 characters."})

        # Verify tool output returned to provider on second call.
        second_transcript = self.provider.complete.call_args_list[1].args[1]
        self.assertEqual(json.loads(second_transcript[-1].content), {"characters": 17, "words": 3})

        trace_res = await asgi_request(self.app, "GET", "/api/harnesses/agent-1/trace")
        self.assertEqual(trace_res.status_code, 200)
        trace = trace_res.json()
        self.assertEqual(trace["status"], "succeeded")
        self.assertEqual(trace["http_status"], 200)
        functions = [step["function"] for step in trace["steps"]]
        self.assertIn("tool:text_stats", functions)
        self.assertNotIn("Ready for review", json.dumps(trace))

    async def test_prompt_error_status_codes_502_504_and_json_500(self):
        await asgi_request(
            self.app, "PUT", "/api/harnesses/agent-1", json_body={"model": "demo", "graph": _sample_graph()},
        )

        # 502 on ModelError
        self.provider.complete.side_effect = ModelError("Provider rejected request.")
        res_502 = await asgi_request(self.app, "POST", "/api/harnesses/agent-1/prompt", json_body={"prompt": "Hi"})
        self.assertEqual(res_502.status_code, 502)
        self.assertEqual(res_502.json(), {"detail": "Provider rejected request."})
        trace_502 = (await asgi_request(self.app, "GET", "/api/harnesses/agent-1/trace")).json()
        self.assertEqual(trace_502["status"], "failed")
        self.assertEqual(trace_502["http_status"], 502)

        # 504 on AgentTimeoutError
        self.provider.complete.side_effect = AgentTimeoutError("Timed out waiting for model.")
        res_504 = await asgi_request(self.app, "POST", "/api/harnesses/agent-1/prompt", json_body={"prompt": "Hi"})
        self.assertEqual(res_504.status_code, 504)
        self.assertEqual(res_504.json(), {"detail": "Timed out waiting for model."})
        trace_504 = (await asgi_request(self.app, "GET", "/api/harnesses/agent-1/trace")).json()
        self.assertEqual(trace_504["status"], "failed")
        self.assertEqual(trace_504["http_status"], 504)

        # 500 JSON on unexpected non-RuntimeError exception from run_agent
        with patch.object(harnesses_module, "run_agent", side_effect=ZeroDivisionError("boom")), \
             self.assertLogs(harnesses_module.logger, level="ERROR"):
            res_500 = await asgi_request(self.app, "POST", "/api/harnesses/agent-1/prompt", json_body={"prompt": "Hi"})
        self.assertEqual(res_500.status_code, 500)
        self.assertTrue(res_500.headers.get("content-type", "").startswith("application/json"))
        self.assertEqual(res_500.json(), {"detail": "The bridge encountered an unexpected error."})
        trace_500 = (await asgi_request(self.app, "GET", "/api/harnesses/agent-1/trace")).json()
        self.assertEqual(trace_500["status"], "failed")
        self.assertEqual(trace_500["http_status"], 500)

    async def test_cancellation_holds_mutex_until_worker_exits_and_sets_cancel_event(self):
        entered = threading.Event()
        release = threading.Event()
        tool_invoked = threading.Event()
        tool = Tool("slow_tool", "Should not run after cancel.", {"type": "object"}, lambda a: tool_invoked.set() or {})
        app = create_app(provider=self.provider, tools=(tool,))

        def blocking_complete(model, messages, tools, *, timeout):
            entered.set()
            release.wait(timeout=5)
            return Message("assistant", "", (ToolCall("slow_tool", {}),))

        self.provider.complete.side_effect = blocking_complete
        await asgi_request(
            app,
            "PUT",
            "/api/harnesses/agent-1",
            json_body={"model": "demo", "graph": _sample_graph(), "tools": ["slow_tool"]},
        )

        prompt_task = asyncio.create_task(
            asgi_request(app, "POST", "/api/harnesses/agent-1/prompt", json_body={"prompt": "Wait"})
        )
        # Wait for the worker thread to enter provider.complete
        for _ in range(100):
            if entered.is_set():
                break
            await asyncio.sleep(0.01)
        self.assertTrue(entered.is_set())

        # Concurrent requests must get 409 while running
        busy = await asgi_request(app, "POST", "/api/harnesses/agent-1/prompt", json_body={"prompt": "Second"})
        self.assertEqual(busy.status_code, 409)

        # Cancel the in-flight request task
        prompt_task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await prompt_task

        # Trace must be marked failed with cancellation step
        trace = (await asgi_request(app, "GET", "/api/harnesses/agent-1/trace")).json()
        self.assertEqual(trace["status"], "failed")
        self.assertTrue(any("cancelled" in step["detail"].lower() for step in trace["steps"]))

        # Mutual exclusion MUST STILL HOLD while the worker thread is blocked
        still_busy_prompt = await asgi_request(app, "POST", "/api/harnesses/agent-1/prompt", json_body={"prompt": "Next"})
        self.assertEqual(still_busy_prompt.status_code, 409)
        still_busy_put = await asgi_request(
            app, "PUT", "/api/harnesses/agent-1", json_body={"model": "demo", "graph": _sample_graph()},
        )
        self.assertEqual(still_busy_put.status_code, 409)
        still_busy_del = await asgi_request(app, "DELETE", "/api/harnesses/agent-1")
        self.assertEqual(still_busy_del.status_code, 409)

        # Release the worker thread; cancel_event prevents slow_tool from running and releases mutex
        release.set()
        self.provider.complete.side_effect = None
        self.provider.complete.return_value = Message("assistant", "Recovered.")
        recovered = None
        for _ in range(100):
            res = await asgi_request(app, "POST", "/api/harnesses/agent-1/prompt", json_body={"prompt": "After"})
            if res.status_code == 200:
                recovered = res
                break
            await asyncio.sleep(0.01)
        self.assertIsNotNone(recovered)
        self.assertEqual(recovered.json(), {"reply": "Recovered."})
        self.assertFalse(tool_invoked.is_set())

    async def test_max_instances_bound_enforced(self):
        for i in range(harnesses_module.MAX_INSTANCES):
            node_id = f"node-{i}"
            res = await asgi_request(
                self.app,
                "PUT",
                f"/api/harnesses/{node_id}",
                json_body={"model": "demo", "graph": _sample_graph(node_id)},
            )
            self.assertEqual(res.status_code, 200)

        # Updating an existing instance at the limit succeeds.
        update = await asgi_request(
            self.app,
            "PUT",
            "/api/harnesses/node-0",
            json_body={"model": "demo2", "graph": _sample_graph("node-0")},
        )
        self.assertEqual(update.status_code, 200)

        # Creating one beyond MAX_INSTANCES returns 409.
        overflow = await asgi_request(
            self.app,
            "PUT",
            "/api/harnesses/node-overflow",
            json_body={"model": "demo", "graph": _sample_graph("node-overflow")},
        )
        self.assertEqual(overflow.status_code, 409)
        self.assertIn("100", overflow.json()["detail"])

        # Deleting one frees a slot.
        await asgi_request(self.app, "DELETE", "/api/harnesses/node-0")
        created = await asgi_request(
            self.app,
            "PUT",
            "/api/harnesses/node-overflow",
            json_body={"model": "demo", "graph": _sample_graph("node-overflow")},
        )
        self.assertEqual(created.status_code, 200)
