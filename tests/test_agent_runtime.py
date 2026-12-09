import json
import threading
from unittest import TestCase
from unittest.mock import Mock

from agent_runtime.contracts import (
    AgentCancelledError,
    AgentTimeoutError,
    Message,
    ModelError,
    Skill,
    Tool,
    ToolCall,
)
from agent_runtime.runner import AgentConfig, MAX_TOOL_RESULT_BYTES, run_agent
from backend.integrations.ollama import OllamaProvider, _from_ollama, _to_ollama
from harness.ollama_harness import OllamaTimeoutError


class AgentRuntimeTests(TestCase):
    def setUp(self):
        self.invoke = Mock(return_value={"words": 2})
        self.tool = Tool("count", "Count words.", {"type": "object"}, self.invoke)
        self.provider = Mock(name="provider", **{"complete.return_value": Message("assistant", "Done.")})
        self.provider.name = "test-provider"

    def test_skill_instructions_and_tool_exchange(self):
        self.provider.complete.side_effect = [
            Message("assistant", "", (ToolCall("count", {"text": "hello there"}, "call-1"),)),
            Message("assistant", "Two words."),
        ]
        events = []
        config = AgentConfig("demo", "Answer clearly.", (self.tool,), (Skill("brief", "", "Be brief."),))
        result = run_agent(self.provider, config, "Count these words.", trace=lambda *event: events.append(event))

        self.assertEqual(result, "Two words.")
        self.invoke.assert_called_once_with({"text": "hello there"})
        _, transcript, tools = self.provider.complete.call_args.args
        self.assertIsInstance(transcript, tuple)
        self.assertEqual(tools, (self.tool,))
        self.assertEqual(transcript[0].content, "Answer clearly.\n\nSkill: brief\nBe brief.")
        self.assertEqual(transcript[-1].tool_call_id, "call-1")
        self.assertEqual(json.loads(transcript[-1].content), {"words": 2})
        self.assertIn(("tool:count", "Tool result returned to the model."), events)
        self.assertNotIn("hello there", str(events))

    def test_duplicate_tool_names_raise_value_error(self):
        duplicate = Tool("count", "Duplicate.", {"type": "object"}, self.invoke)
        with self.assertRaisesRegex(ValueError, "unique"):
            run_agent(self.provider, AgentConfig("demo", tools=(self.tool, duplicate)), "Test")
        self.provider.complete.assert_not_called()

    def test_unknown_tool_rejects_the_batch_before_invocation(self):
        self.provider.complete.return_value = Message("assistant", "", (
            ToolCall("count", {}), ToolCall("unknown", {}),
        ))
        with self.assertRaisesRegex(RuntimeError, "not enabled"):
            run_agent(self.provider, AgentConfig("demo", tools=(self.tool,)), "Test")
        self.invoke.assert_not_called()

    def test_call_limit_stops_repeated_tool_requests(self):
        self.provider.complete.return_value = Message("assistant", "", (ToolCall("count", {}),))
        with self.assertRaisesRegex(RuntimeError, "tool-call limit"):
            run_agent(self.provider, AgentConfig("demo", tools=(self.tool,)), "Test", max_tool_calls=2)
        self.assertEqual(self.invoke.call_count, 2)

    def test_batch_exceeding_remaining_calls_rejects_before_invocation(self):
        self.provider.complete.side_effect = [
            Message("assistant", "", (ToolCall("count", {}),)),
            Message("assistant", "", (ToolCall("count", {}), ToolCall("count", {}))),
        ]
        with self.assertRaisesRegex(RuntimeError, "tool-call limit"):
            run_agent(self.provider, AgentConfig("demo", tools=(self.tool,)), "Test", max_tool_calls=2)
        self.assertEqual(self.invoke.call_count, 1)

    def test_tool_errors_hide_handler_payloads(self):
        self.invoke.side_effect = ValueError("internal argument detail")
        self.provider.complete.return_value = Message("assistant", "", (ToolCall("count", {}),))
        with self.assertRaisesRegex(RuntimeError, r"^Tool count failed\.$"):
            run_agent(self.provider, AgentConfig("demo", tools=(self.tool,)), "Test")

    def test_tool_result_byte_limit_enforced_for_multibyte_utf8(self):
        # 5,000 four-byte emoji characters = 20,000 UTF-8 bytes (> MAX_TOOL_RESULT_BYTES)
        emoji_text = "\U0001f680" * 5_000
        self.assertLess(len(emoji_text), MAX_TOOL_RESULT_BYTES)
        self.assertGreater(len(json.dumps(emoji_text, ensure_ascii=False).encode("utf-8")), MAX_TOOL_RESULT_BYTES)
        self.invoke.return_value = emoji_text
        self.provider.complete.return_value = Message("assistant", "", (ToolCall("count", {}),))

        with self.assertRaisesRegex(RuntimeError, r"^Tool count failed\.$"):
            run_agent(self.provider, AgentConfig("demo", tools=(self.tool,)), "Test")

    def test_non_json_and_nan_tool_results_fail_cleanly(self):
        for bad_result in (object(), {"score": float("nan")}, {"score": float("inf")}):
            with self.subTest(bad_result=bad_result):
                self.invoke.return_value = bad_result
                self.provider.complete.return_value = Message("assistant", "", (ToolCall("count", {}),))
                with self.assertRaisesRegex(RuntimeError, r"^Tool count failed\.$"):
                    run_agent(self.provider, AgentConfig("demo", tools=(self.tool,)), "Test")

    def test_invalid_reply_role_and_content_rejected(self):
        self.provider.complete.return_value = Message("user", "Wrong role")
        with self.assertRaisesRegex(RuntimeError, "invalid message role"):
            run_agent(self.provider, AgentConfig("demo"), "Test")

        self.provider.complete.return_value = Message("assistant", None)  # type: ignore[arg-type]
        with self.assertRaisesRegex(RuntimeError, "invalid message content"):
            run_agent(self.provider, AgentConfig("demo"), "Test")

    def test_non_dict_tool_arguments_rejected_before_invocation(self):
        self.provider.complete.return_value = Message("assistant", "", (
            ToolCall("count", {"text": "ok"}),
            ToolCall("count", "not-a-dict"),  # type: ignore[arg-type]
        ))
        with self.assertRaisesRegex(RuntimeError, "invalid tool arguments"):
            run_agent(self.provider, AgentConfig("demo", tools=(self.tool,)), "Test")
        self.invoke.assert_not_called()

    def test_tool_argument_mutation_does_not_corrupt_message_history(self):
        def mutating_tool(args):
            args["nested"]["items"].append("mutated")
            args["extra"] = True
            return {"ok": True}

        tool = Tool("mutate", "Mutates its input.", {"type": "object"}, mutating_tool)
        original_args = {"nested": {"items": ["a"]}}
        seen_transcripts = []

        def fake_complete(model, messages, tools, *, timeout):
            seen_transcripts.append(messages)
            if len(seen_transcripts) == 1:
                return Message("assistant", "", (ToolCall("mutate", original_args, "c1"),))
            return Message("assistant", "Done.")

        self.provider.complete.side_effect = fake_complete
        reply = run_agent(self.provider, AgentConfig("demo", tools=(tool,)), "Test")

        self.assertEqual(reply, "Done.")
        self.assertEqual(original_args, {"nested": {"items": ["a"]}})
        self.assertEqual(seen_transcripts[1][1].calls[0].arguments, {"nested": {"items": ["a"]}})

    def test_unexpected_provider_errors_hide_payloads(self):
        self.provider.complete.side_effect = RuntimeError("secret prompt content")
        with self.assertRaisesRegex(RuntimeError, r"^The model provider failed to respond\.$"):
            run_agent(self.provider, AgentConfig("demo"), "Test")

    def test_expired_budget_does_not_call_provider_or_log_request(self):
        events = []
        with self.assertRaises(AgentTimeoutError):
            run_agent(self.provider, AgentConfig("demo"), "Test", timeout=0, trace=lambda *e: events.append(e))
        self.provider.complete.assert_not_called()
        self.assertEqual(events, [])

    def test_cancel_event_stops_before_provider_and_before_tools(self):
        cancel = threading.Event()
        cancel.set()
        events = []
        with self.assertRaises(AgentCancelledError):
            run_agent(
                self.provider,
                AgentConfig("demo"),
                "Test",
                trace=lambda *e: events.append(e),
                cancel_event=cancel,
            )
        self.provider.complete.assert_not_called()
        self.assertEqual(events, [])

        # Cancelled during first tool prevents second tool from running.
        cancel2 = threading.Event()

        def first_tool_cancels(_args):
            cancel2.set()
            return {"ok": True}

        t1 = Tool("first", "First tool.", {"type": "object"}, first_tool_cancels)
        t2_invoke = Mock(return_value={"ok": True})
        t2 = Tool("second", "Second tool.", {"type": "object"}, t2_invoke)
        self.provider.complete.return_value = Message("assistant", "", (
            ToolCall("first", {}),
            ToolCall("second", {}),
        ))
        with self.assertRaises(AgentCancelledError):
            run_agent(self.provider, AgentConfig("demo", tools=(t1, t2)), "Test", cancel_event=cancel2)
        t2_invoke.assert_not_called()

    def test_ollama_serializes_tool_calls_and_results_with_call_ids(self):
        request = Mock(side_effect=[
            {"role": "assistant", "content": None, "tool_calls": [
                {"id": "call-42", "function": {"name": "count", "arguments": {"text": "hello there"}}},
            ]},
            {"role": "assistant", "content": "Two words."},
        ])
        provider = OllamaProvider(request)
        self.assertEqual(provider.name, "ollama_harness.chat_message")

        result = run_agent(provider, AgentConfig("demo", tools=(self.tool,)), "Count")
        self.assertEqual(result, "Two words.")
        _, messages = request.call_args.args
        self.assertEqual(messages[-2]["content"], "")
        self.assertEqual(messages[-2]["tool_calls"][0]["id"], "call-42")
        self.assertEqual(messages[-2]["tool_calls"][0]["function"]["name"], "count")
        self.assertEqual(messages[-1]["tool_name"], "count")
        self.assertEqual(request.call_args.kwargs["tools"][0]["function"]["parameters"], {"type": "object"})

    def test_ollama_to_and_from_edge_cases(self):
        msg_without_id = Message("assistant", "", (ToolCall("count", {"text": "hi"}, None),))
        serialized = _to_ollama(msg_without_id)
        self.assertNotIn("id", serialized["tool_calls"][0])

        parsed = _from_ollama({"role": "assistant", "content": None, "tool_calls": None})
        self.assertEqual(parsed, Message("assistant", "", ()))

        for bad_raw in (
            "not-a-dict",
            {"role": "user", "content": "hi"},
            {"role": "assistant", "content": 123},
            {"role": "assistant", "content": "", "tool_calls": "bad"},
            {"role": "assistant", "content": "", "tool_calls": ["not-a-dict"]},
            {"role": "assistant", "content": "", "tool_calls": [{"function": "bad"}]},
            {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": 1, "arguments": {}}}]},
            {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": "count", "arguments": []}}]},
        ):
            with self.subTest(bad_raw=bad_raw):
                with self.assertRaises(ModelError):
                    _from_ollama(bad_raw)  # type: ignore[arg-type]

    def test_ollama_provider_propagates_timeout_as_agent_timeout_error(self):
        request = Mock(side_effect=OllamaTimeoutError("Ollama did not respond within the request time limit."))
        with self.assertRaises(AgentTimeoutError):
            run_agent(OllamaProvider(request), AgentConfig("demo"), "Hi")
