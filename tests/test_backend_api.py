import asyncio
import json
import threading
import unittest
from unittest.mock import Mock, patch

from agent_runtime.contracts import AgentTimeoutError, Message, ModelError, Skill, Tool, ToolCall
from backend import harnesses as harnesses_module
from backend import models as models_module
from backend.main import _is_loopback_origin, create_app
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
    raw_headers: list[tuple[str, str]] | None = None,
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

    header_pairs = [(k.encode("latin-1"), v.encode("latin-1")) for k, v in req_headers.items()]
    if raw_headers:
        header_pairs.extend((k.lower().encode("latin-1"), v.encode("latin-1")) for k, v in raw_headers)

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
        "headers": header_pairs,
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

    async def test_ollama_models_returns_json_500_on_unexpected_exception(self):
        app_boom = create_app(
            provider=self.provider,
            list_models_fn=Mock(side_effect=ZeroDivisionError("internal detail")),
        )
        with self.assertLogs(models_module.logger, level="ERROR"):
            res = await asgi_request(app_boom, "GET", "/api/ollama/models")
        self.assertEqual(res.status_code, 500)
        self.assertTrue(res.headers.get("content-type", "").startswith("application/json"))
        self.assertEqual(res.json(), {"detail": "The bridge encountered an unexpected error."})

    async def test_cancelled_request_drops_late_worker_trace_steps_and_clamps_elapsed_ms(self):
        entered = threading.Event()
        release = threading.Event()
        late_step_sent = threading.Event()

        def fake_run_agent(provider, config, prompt, *, trace=None, cancel_event=None):
            if trace:
                trace("worker", "Started work.")
            entered.set()
            release.wait(timeout=5)
            if trace:
                trace("worker", "Late step after cancel.")
                late_step_sent.set()
            return "Late reply"

        await asgi_request(
            self.app,
            "PUT",
            "/api/harnesses/agent-1",
            json_body={"model": "demo", "graph": _sample_graph()},
        )

        with patch.object(harnesses_module, "run_agent", side_effect=fake_run_agent):
            prompt_task = asyncio.create_task(
                asgi_request(self.app, "POST", "/api/harnesses/agent-1/prompt", json_body={"prompt": "Go"})
            )
            for _ in range(100):
                if entered.is_set():
                    break
                await asyncio.sleep(0.01)
            self.assertTrue(entered.is_set())

            prompt_task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await prompt_task

            trace_after_cancel = (await asgi_request(self.app, "GET", "/api/harnesses/agent-1/trace")).json()
            self.assertEqual(trace_after_cancel["status"], "failed")
            step_count_after_cancel = len(trace_after_cancel["steps"])

            release.set()
            for _ in range(100):
                if late_step_sent.is_set():
                    break
                await asyncio.sleep(0.01)
            self.assertTrue(late_step_sent.is_set())
            # Allow any queued call_soon_threadsafe callbacks and done callbacks to flush.
            for _ in range(10):
                await asyncio.sleep(0.01)

            trace_final = (await asgi_request(self.app, "GET", "/api/harnesses/agent-1/trace")).json()
            self.assertEqual(len(trace_final["steps"]), step_count_after_cancel)
            self.assertFalse(any(step["detail"] == "Late step after cancel." for step in trace_final["steps"]))

        # Verify monotonic elapsed_ms clamping when a worker timestamp precedes an earlier recorded step.
        timestamps = iter([100.0, 100.050, 100.010, 100.020])

        def fake_monotonic():
            return next(timestamps, 100.100)

        def fake_run_agent_monotonic(provider, config, prompt, *, trace=None, cancel_event=None):
            if trace:
                trace("worker", "Out-of-order timestamp.")
            return "Ok"

        with patch.object(harnesses_module, "monotonic", side_effect=fake_monotonic), \
             patch.object(harnesses_module, "run_agent", side_effect=fake_run_agent_monotonic):
            res = await asgi_request(
                self.app, "POST", "/api/harnesses/agent-1/prompt", json_body={"prompt": "Monotonic"},
            )
        self.assertEqual(res.status_code, 200)
        trace_mono = (await asgi_request(self.app, "GET", "/api/harnesses/agent-1/trace")).json()
        elapsed = [step["elapsed_ms"] for step in trace_mono["steps"]]
        self.assertGreaterEqual(len(elapsed), 3)
        self.assertEqual(elapsed, sorted(elapsed))

    async def test_running_node_not_released_before_trace_finalized(self):
        await asgi_request(
            self.app,
            "PUT",
            "/api/harnesses/agent-1",
            json_body={"model": "demo", "graph": _sample_graph()},
        )

        real_shield = harnesses_module.shield
        observed: dict[str, object] = {}

        async def observing_shield(fut):
            result = await real_shield(fut)
            # Worker thread has finished, but run_prompt has not finalized trace or returned yet.
            observed["fut_done"] = fut.done()
            race_prompt = await asgi_request(
                self.app, "POST", "/api/harnesses/agent-1/prompt", json_body={"prompt": "Race"},
            )
            observed["race_status"] = race_prompt.status_code
            mid_trace = (await asgi_request(self.app, "GET", "/api/harnesses/agent-1/trace")).json()
            observed["mid_trace_status"] = mid_trace["status"]
            return result

        with patch.object(harnesses_module, "shield", side_effect=observing_shield):
            first = await asgi_request(
                self.app, "POST", "/api/harnesses/agent-1/prompt", json_body={"prompt": "First"},
            )
        self.assertEqual(first.status_code, 200)
        self.assertTrue(observed["fut_done"])
        self.assertEqual(observed["race_status"], 409)
        self.assertEqual(observed["mid_trace_status"], "running")

        # After run_prompt returns, trace is finalized and mutex is released.
        final_trace = (await asgi_request(self.app, "GET", "/api/harnesses/agent-1/trace")).json()
        self.assertEqual(final_trace["status"], "succeeded")
        self.assertEqual(final_trace["http_status"], 200)

        second = await asgi_request(
            self.app, "POST", "/api/harnesses/agent-1/prompt", json_body={"prompt": "Second"},
        )
        self.assertEqual(second.status_code, 200)

    async def test_non_finite_json_payload_returns_422_json(self):
        await asgi_request(
            self.app,
            "PUT",
            "/api/harnesses/agent-1",
            json_body={"model": "demo", "graph": _sample_graph()},
        )

        for method, path, raw_body in (
            ("POST", "/api/harnesses/agent-1/prompt", b'{"prompt": NaN}'),
            ("POST", "/api/harnesses/agent-1/prompt", b'{"prompt": "hi", "extra": Infinity}'),
            ("POST", "/api/harnesses/agent-1/prompt", b'{"prompt": -Infinity}'),
            (
                "PUT",
                "/api/harnesses/agent-1",
                b'{"model": "demo", "graph": {"nodes": [{"id": NaN, "name": "A"}], "edges": []}}',
            ),
        ):
            with self.subTest(method=method, path=path, raw_body=raw_body):
                res = await asgi_request(
                    self.app,
                    method,
                    path,
                    raw_body=raw_body,
                    headers={"Content-Type": "application/json"},
                )
                self.assertEqual(res.status_code, 422)
                self.assertTrue(res.headers.get("content-type", "").startswith("application/json"))
                payload = res.json()
                self.assertIn("detail", payload)
                self.assertIsInstance(payload["detail"], list)
                self.assertTrue(payload["detail"])

    async def test_origin_header_rejects_duplicates_whitespace_control_chars_and_non_ascii_digits(self):
        # Multiple Origin headers must always be rejected, even when the first or all look loopback.
        for origin_list in (
            [("Origin", "http://localhost:5173"), ("Origin", "http://evil.com")],
            [("Origin", "http://evil.com"), ("Origin", "http://localhost:5173")],
            [("Origin", "http://localhost:5173"), ("Origin", "http://localhost:5173")],
        ):
            with self.subTest(origin_list=origin_list):
                res = await asgi_request(self.app, "GET", "/api/health", raw_headers=origin_list)
                self.assertEqual(res.status_code, 403)
                self.assertEqual(res.json(), {"detail": "Cross-origin requests are not allowed."})

        # Whitespace and control characters must not be stripped/accepted.
        for bad_origin in (
            " http://localhost:5173",
            "http://localhost:5173 ",
            "\thttp://localhost:5173",
            "http://localhost:5173\n",
            "http://localhost:5173\r",
            "http://127.0.0.1:0",
            "http://127.0.0.1:65536",
        ):
            with self.subTest(bad_origin=bad_origin):
                res = await asgi_request(self.app, "GET", "/api/health", headers={"Origin": bad_origin})
                self.assertEqual(res.status_code, 403)
                self.assertEqual(res.json(), {"detail": "Cross-origin requests are not allowed."})

        # Non-ASCII digits in port must be rejected (re.ASCII).
        for non_ascii_origin in (
            "http://localhost:\uff15\uff11\uff17\uff13",
            "http://localhost:\u0665\u0661\u0667\u0663",
            "http://127.0.0.1:\u00b2",
        ):
            with self.subTest(non_ascii_origin=non_ascii_origin):
                self.assertFalse(_is_loopback_origin(non_ascii_origin))

    async def test_cancelled_request_releases_running_node_when_event_loop_closes(self):
        await asgi_request(
            self.app,
            "PUT",
            "/api/harnesses/agent-1",
            json_body={"model": "demo", "graph": _sample_graph()},
        )

        # Scenario 1: Worker finishes right before the event loop closes without running done callbacks.
        # Scenario 2: Event loop closes while worker is still running, and worker finishes afterward.
        for close_before_worker_exit in (False, True):
            with self.subTest(close_before_worker_exit=close_before_worker_exit):
                entered = threading.Event()
                release = threading.Event()
                worker_exited = threading.Event()
                loop_error: list[BaseException] = []

                def blocking_complete(model, messages, tools, *, timeout):
                    entered.set()
                    release.wait(timeout=5)
                    return Message("assistant", "Late.")

                def tracked_complete(model, messages, tools, *, timeout):
                    try:
                        return blocking_complete(model, messages, tools, timeout=timeout)
                    finally:
                        worker_exited.set()

                self.provider.complete.side_effect = tracked_complete

                def run_cancelled_request_on_disposable_loop() -> None:
                    disposable_loop = asyncio.new_event_loop()
                    asyncio.set_event_loop(disposable_loop)
                    try:
                        async def cancel_in_flight() -> None:
                            task = asyncio.create_task(
                                asgi_request(
                                    self.app,
                                    "POST",
                                    "/api/harnesses/agent-1/prompt",
                                    json_body={"prompt": "Cancel me"},
                                )
                            )
                            for _ in range(100):
                                if entered.is_set():
                                    break
                                await asyncio.sleep(0.01)
                            if not entered.is_set():
                                raise AssertionError("Worker did not enter provider.complete")
                            task.cancel()
                            try:
                                await task
                            except asyncio.CancelledError:
                                pass
                            if not close_before_worker_exit:
                                # Release worker and wait for it to finish, then return immediately
                                # so disposable_loop.close() drops any queued done callbacks.
                                release.set()
                                worker_exited.wait(timeout=5)

                        disposable_loop.run_until_complete(cancel_in_flight())
                    except BaseException as exc:
                        loop_error.append(exc)
                    finally:
                        disposable_loop.close()

                thread = threading.Thread(target=run_cancelled_request_on_disposable_loop)
                thread.start()
                thread.join(timeout=5)
                self.assertFalse(thread.is_alive())
                self.assertEqual(loop_error, [])

                if close_before_worker_exit:
                    # While the worker is still blocked after loop1 closed, running_node stays held.
                    busy = await asgi_request(
                        self.app,
                        "POST",
                        "/api/harnesses/agent-1/prompt",
                        json_body={"prompt": "Still busy"},
                    )
                    self.assertEqual(busy.status_code, 409)
                    release.set()
                    self.assertTrue(worker_exited.wait(timeout=5))

                # Once the worker exits, running_node must be released without loop1 done callbacks.
                self.provider.complete.side_effect = None
                self.provider.complete.return_value = Message("assistant", "Recovered after loop close.")
                recovered = None
                for _ in range(100):
                    res = await asgi_request(
                        self.app,
                        "POST",
                        "/api/harnesses/agent-1/prompt",
                        json_body={"prompt": "After loop close"},
                    )
                    if res.status_code == 200:
                        recovered = res
                        break
                    await asyncio.sleep(0.01)
                self.assertIsNotNone(recovered)
                self.assertEqual(recovered.json(), {"reply": "Recovered after loop close."})

    async def test_validation_error_handles_lone_surrogates_and_deeply_nested_json_without_raw_input(self):
        await asgi_request(
            self.app,
            "PUT",
            "/api/harnesses/agent-1",
            json_body={"model": "demo", "graph": _sample_graph()},
        )

        nested_980 = b"[" * 980 + b"]" * 980
        cases = (
            ("lone_surrogate_value", b'{"prompt": "\\ud800"}'),
            ("lone_surrogate_key", b'{"\\ud800": "x"}'),
            ("deeply_nested_array", nested_980),
            ("deeply_nested_prompt_value", b'{"prompt":' + nested_980 + b"}"),
        )
        for label, raw_body in cases:
            with self.subTest(case=label):
                res = await asgi_request(
                    self.app,
                    "POST",
                    "/api/harnesses/agent-1/prompt",
                    raw_body=raw_body,
                    headers={"Content-Type": "application/json"},
                )
                self.assertEqual(res.status_code, 422)
                self.assertTrue(res.headers.get("content-type", "").startswith("application/json"))
                payload = res.json()
                self.assertIn("detail", payload)
                self.assertIsInstance(payload["detail"], list)
                self.assertTrue(payload["detail"])
                for entry in payload["detail"]:
                    self.assertNotIn("input", entry)
                    self.assertIsInstance(entry["msg"], str)
                    self.assertIsInstance(entry["loc"], list)
                    self.assertTrue(all(isinstance(item, (str, int)) and not isinstance(item, bool) for item in entry["loc"]))

    async def test_duplicate_content_type_headers_rejected_with_415_json(self):
        await asgi_request(
            self.app,
            "PUT",
            "/api/harnesses/agent-1",
            json_body={"model": "demo", "graph": _sample_graph()},
        )

        duplicate_header_cases = (
            [("content-type", "application/json"), ("content-type", "text/plain")],
            [("content-type", "text/plain"), ("content-type", "application/json")],
            [("content-type", "application/json"), ("content-type", "application/json")],
        )
        for method, path, raw_body in (
            ("POST", "/api/harnesses/agent-1/prompt", b'{"prompt": "Hello"}'),
            ("PUT", "/api/harnesses/agent-1", json.dumps({"model": "demo", "graph": _sample_graph()}).encode("utf-8")),
        ):
            for header_list in duplicate_header_cases:
                with self.subTest(method=method, header_list=header_list):
                    res = await asgi_request(
                        self.app,
                        method,
                        path,
                        raw_body=raw_body,
                        raw_headers=header_list,
                    )
                    self.assertEqual(res.status_code, 415)
                    self.assertTrue(res.headers.get("content-type", "").startswith("application/json"))
                    self.assertEqual(res.json(), {"detail": "Content-Type must be application/json."})

    async def test_lone_surrogates_in_ollama_and_provider_replies_and_errors_serialize_cleanly(self):
        class _FakeResponse:
            def __init__(self, body: bytes):
                self._body = body
                self._read = False

            def read(self, size: int = -1) -> bytes:
                if self._read:
                    return b""
                self._read = True
                return self._body if size < 0 else self._body[:size]

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        # End-to-end through OllamaProvider with lone surrogate in Ollama JSON reply.
        default_app = create_app()
        put_default = await asgi_request(
            default_app,
            "PUT",
            "/api/harnesses/agent-1",
            json_body={"model": "demo", "graph": _sample_graph()},
        )
        self.assertEqual(put_default.status_code, 200)

        surrogate_body = b'{"message":{"role":"assistant","content":"hi \\ud800"}}'
        with patch("harness.ollama_harness._OPENER.open", return_value=_FakeResponse(surrogate_body)):
            ollama_res = await asgi_request(
                default_app,
                "POST",
                "/api/harnesses/agent-1/prompt",
                json_body={"prompt": "Hello"},
            )
        self.assertEqual(ollama_res.status_code, 200)
        self.assertEqual(ollama_res.json(), {"reply": "hi ?"})
        ollama_trace = await asgi_request(default_app, "GET", "/api/harnesses/agent-1/trace")
        self.assertEqual(ollama_trace.status_code, 200)
        self.assertEqual(ollama_trace.json()["status"], "succeeded")
        self.assertEqual(ollama_trace.json()["http_status"], 200)

        # Custom provider returning lone surrogate reply or raising ModelError/AgentTimeoutError with lone surrogate.
        await asgi_request(
            self.app,
            "PUT",
            "/api/harnesses/agent-1",
            json_body={"model": "demo", "graph": _sample_graph()},
        )
        self.provider.complete.return_value = Message("assistant", "reply \ud800 end")
        custom_ok = await asgi_request(
            self.app,
            "POST",
            "/api/harnesses/agent-1/prompt",
            json_body={"prompt": "Hello"},
        )
        self.assertEqual(custom_ok.status_code, 200)
        self.assertEqual(custom_ok.json(), {"reply": "reply ? end"})

        self.provider.complete.side_effect = ModelError("bad \ud800")
        custom_502 = await asgi_request(
            self.app,
            "POST",
            "/api/harnesses/agent-1/prompt",
            json_body={"prompt": "Hello"},
        )
        self.assertEqual(custom_502.status_code, 502)
        self.assertEqual(custom_502.json(), {"detail": "bad ?"})
        trace_502 = await asgi_request(self.app, "GET", "/api/harnesses/agent-1/trace")
        self.assertEqual(trace_502.status_code, 200)
        self.assertEqual(trace_502.json()["status"], "failed")
        self.assertEqual(trace_502.json()["http_status"], 502)
        self.assertEqual(trace_502.json()["steps"][-1]["detail"], "bad ?")

        self.provider.complete.side_effect = AgentTimeoutError("slow \ud800")
        custom_504 = await asgi_request(
            self.app,
            "POST",
            "/api/harnesses/agent-1/prompt",
            json_body={"prompt": "Hello"},
        )
        self.assertEqual(custom_504.status_code, 504)
        self.assertEqual(custom_504.json(), {"detail": "slow ?"})
        trace_504 = await asgi_request(self.app, "GET", "/api/harnesses/agent-1/trace")
        self.assertEqual(trace_504.status_code, 200)
        self.assertEqual(trace_504.json()["steps"][-1]["detail"], "slow ?")

        # /api/ollama/models errors and replies containing lone surrogates also serialize cleanly.
        models_err_app = create_app(
            provider=self.provider,
            list_models_fn=Mock(side_effect=RuntimeError("models \ud800")),
        )
        models_502 = await asgi_request(models_err_app, "GET", "/api/ollama/models")
        self.assertEqual(models_502.status_code, 502)
        self.assertEqual(models_502.json(), {"detail": "models ?"})

        models_timeout_app = create_app(
            provider=self.provider,
            list_models_fn=Mock(side_effect=OllamaTimeoutError("timeout \ud800")),
        )
        models_504 = await asgi_request(models_timeout_app, "GET", "/api/ollama/models")
        self.assertEqual(models_504.status_code, 504)
        self.assertEqual(models_504.json(), {"detail": "timeout ?"})

    async def test_duplicate_host_headers_rejected_with_400_json(self):
        await asgi_request(
            self.app,
            "PUT",
            "/api/harnesses/agent-1",
            json_body={"model": "demo", "graph": _sample_graph()},
        )

        duplicate_hosts = [
            [("host", "127.0.0.1:8010"), ("host", "evil.com")],
            [("host", "127.0.0.1:8010"), ("host", "127.0.0.1:8010")],
        ]
        routes = (
            ("GET", "/api/health", None),
            ("PUT", "/api/harnesses/agent-1", {"model": "demo", "graph": _sample_graph()}),
            ("POST", "/api/harnesses/agent-1/prompt", {"prompt": "Hi"}),
            ("DELETE", "/api/harnesses/agent-1", None),
        )
        for method, path, json_body in routes:
            for host_headers in duplicate_hosts:
                with self.subTest(method=method, path=path, host_headers=host_headers):
                    res = await asgi_request(
                        self.app,
                        method,
                        path,
                        json_body=json_body,
                        headers={"host": None},
                        raw_headers=host_headers,
                    )
                    self.assertEqual(res.status_code, 400)
                    self.assertTrue(res.headers.get("content-type", "").startswith("application/json"))
                    self.assertEqual(res.json(), {"detail": "Invalid host header."})

    async def test_extensions_endpoint_sanitizes_lone_surrogates_and_str_subclasses(self):
        class _ThrowingEncodeStr(str):
            def encode(self, *_args, **_kwargs):
                raise AssertionError("custom encode must not be called")

        surrogate_tool = Tool(
            "surrogate_tool",
            _ThrowingEncodeStr("Counts \ud800 tokens."),
            {"type": "object"},
            lambda a: a,
        )
        surrogate_skill = Skill(
            "surrogate-skill",
            "Concise \ud801 skill.",
            "Be brief.",
        )
        app = create_app(
            provider=self.provider,
            tools=(surrogate_tool,),
            skills=(surrogate_skill,),
        )
        res = await asgi_request(app, "GET", "/api/extensions")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(
            res.json(),
            {
                "tools": [{"name": "surrogate_tool", "description": "Counts ? tokens."}],
                "skills": [{"name": "surrogate-skill", "description": "Concise ? skill."}],
            },
        )

    async def test_backend_sanitizers_bypass_str_and_bytes_subclass_overrides(self):
        from backend import schemas as schemas_module
        from backend.main import _sanitize_error_value
        from backend.schemas import safe_error_detail, sanitize_utf8

        self.assertFalse(hasattr(schemas_module, "is_valid_model_tag"))
        self.assertFalse(hasattr(harnesses_module, "OllamaTimeoutError"))

        class _FakeBytes:
            def __init__(self, raw: str):
                self._raw = raw

            def decode(self, *_args, **_kwargs) -> str:
                return self._raw

        class _SurrogateKeepingStr(str):
            def encode(self, *_args, **_kwargs):
                return _FakeBytes(self)

        class _ThrowingEncodeStr(str):
            def encode(self, *_args, **_kwargs):
                raise AssertionError("custom encode must not be called")

        class _ThrowingDecodeBytes(bytes):
            def decode(self, *_args, **_kwargs):
                raise AssertionError("custom decode must not be called")

        for fn in (sanitize_utf8, _sanitize_error_value):
            for text, expected in (
                (_SurrogateKeepingStr("a \ud800 b"), "a ? b"),
                (_ThrowingEncodeStr("c \ud801 d"), "c ? d"),
            ):
                sanitized = fn(text)
                self.assertIs(type(sanitized), str)
                self.assertEqual(sanitized, expected)

        for fn in (sanitize_utf8, _sanitize_error_value):
            sanitized_bytes = fn(_ThrowingDecodeBytes(b"bad \xff bytes"))
            self.assertIs(type(sanitized_bytes), str)
            self.assertEqual(sanitized_bytes, "bad \ufffd bytes")

        self.assertEqual(safe_error_detail(RuntimeError(""), "Fallback."), "Fallback.")
        self.assertEqual(safe_error_detail(RuntimeError("err \ud800"), "Fallback."), "err ?")

        # End-to-end check on /api/ollama/models with str subclass returning lone surrogate.
        models_app = create_app(
            provider=self.provider,
            list_models_fn=lambda: [_ThrowingEncodeStr("model-\ud800")],
        )
        models_res = await asgi_request(models_app, "GET", "/api/ollama/models")
        self.assertEqual(models_res.status_code, 200)
        self.assertEqual(models_res.json(), {"models": ["model-?"]})

    async def test_broken_str_in_provider_and_model_errors_returns_clean_json_and_failed_trace(self):
        class _BadStrObj:
            def __str__(self):
                raise ValueError("secret __str__ failure")

        await asgi_request(
            self.app,
            "PUT",
            "/api/harnesses/agent-1",
            json_body={"model": "demo", "graph": _sample_graph()},
        )

        # Provider raising ModelError(BadStrObj()) -> clean 502 JSON and trace marked failed (never stuck running).
        self.provider.complete.side_effect = ModelError(_BadStrObj())
        res_502 = await asgi_request(
            self.app, "POST", "/api/harnesses/agent-1/prompt", json_body={"prompt": "Hi"},
        )
        self.assertEqual(res_502.status_code, 502)
        self.assertTrue(res_502.headers.get("content-type", "").startswith("application/json"))
        self.assertEqual(res_502.json(), {"detail": "The agent run failed."})
        trace_502 = (await asgi_request(self.app, "GET", "/api/harnesses/agent-1/trace")).json()
        self.assertEqual(trace_502["status"], "failed")
        self.assertEqual(trace_502["http_status"], 502)
        self.assertEqual(trace_502["steps"][-1]["detail"], "The agent run failed.")

        # Provider raising AgentTimeoutError(BadStrObj()) -> clean 504 JSON and trace marked failed.
        self.provider.complete.side_effect = AgentTimeoutError(_BadStrObj())
        res_504 = await asgi_request(
            self.app, "POST", "/api/harnesses/agent-1/prompt", json_body={"prompt": "Hi"},
        )
        self.assertEqual(res_504.status_code, 504)
        self.assertEqual(res_504.json(), {"detail": "The agent run exceeded its time limit."})
        trace_504 = (await asgi_request(self.app, "GET", "/api/harnesses/agent-1/trace")).json()
        self.assertEqual(trace_504["status"], "failed")
        self.assertEqual(trace_504["http_status"], 504)

        # Subsequent prompt succeeds (mutex released cleanly).
        self.provider.complete.side_effect = None
        self.provider.complete.return_value = Message("assistant", "Recovered.")
        res_ok = await asgi_request(
            self.app, "POST", "/api/harnesses/agent-1/prompt", json_body={"prompt": "Retry"},
        )
        self.assertEqual(res_ok.status_code, 200)
        self.assertEqual(res_ok.json(), {"reply": "Recovered."})

        # /api/ollama/models also returns clean 504 / 502 fallback JSON on broken __str__.
        models_504_app = create_app(
            provider=self.provider,
            list_models_fn=Mock(side_effect=OllamaTimeoutError(_BadStrObj())),
        )
        models_504 = await asgi_request(models_504_app, "GET", "/api/ollama/models")
        self.assertEqual(models_504.status_code, 504)
        self.assertEqual(
            models_504.json(),
            {"detail": "Ollama did not respond within the request time limit."},
        )

        models_502_app = create_app(
            provider=self.provider,
            list_models_fn=Mock(side_effect=RuntimeError(_BadStrObj())),
        )
        models_502 = await asgi_request(models_502_app, "GET", "/api/ollama/models")
        self.assertEqual(models_502.status_code, 502)
        self.assertEqual(models_502.json(), {"detail": "Failed to list Ollama models."})


