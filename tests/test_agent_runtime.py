import io
import json
import threading
from unittest import TestCase
from unittest.mock import Mock, patch

from agent_runtime import runner as runner_module
from agent_runtime.contracts import (
    AgentCancelledError,
    AgentTimeoutError,
    Message,
    ModelError,
    Skill,
    Tool,
    ToolCall,
)
from agent_runtime.runner import AgentConfig, MAX_TIMEOUT_SECONDS, MAX_TOOL_RESULT_BYTES, run_agent
from backend.integrations.ollama import OllamaProvider, _from_ollama, _to_ollama
from harness import ollama_harness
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

    def test_non_finite_or_non_numeric_timeout_rejected(self):
        for bad_timeout in (float("nan"), float("inf"), float("-inf"), True, False, "10", None):
            with self.subTest(timeout=bad_timeout):
                with self.assertRaisesRegex(ValueError, "finite number"):
                    run_agent(self.provider, AgentConfig("demo"), "Test", timeout=bad_timeout)  # type: ignore[arg-type]
        self.provider.complete.assert_not_called()

        for huge_timeout in (MAX_TIMEOUT_SECONDS + 1, 1e10, 1e308):
            with self.subTest(timeout=huge_timeout):
                with self.assertRaisesRegex(ValueError, r"timeout must be a finite number <= 86400\."):
                    run_agent(self.provider, AgentConfig("demo"), "Test", timeout=huge_timeout)
        self.provider.complete.assert_not_called()

        with self.assertRaises(AgentTimeoutError):
            run_agent(self.provider, AgentConfig("demo"), "Test", timeout=-1)
        self.provider.complete.assert_not_called()

        self.assertEqual(
            run_agent(self.provider, AgentConfig("demo"), "Test", timeout=MAX_TIMEOUT_SECONDS),
            "Done.",
        )

    def test_invalid_max_tool_calls_rejected_upfront(self):
        for bad_max in (-1, -100, True, False, 1.5, "4", None):
            with self.subTest(max_tool_calls=bad_max):
                with self.assertRaisesRegex(ValueError, r"^max_tool_calls must be a non-negative integer\.$"):
                    run_agent(self.provider, AgentConfig("demo"), "Test", max_tool_calls=bad_max)  # type: ignore[arg-type]
        self.provider.complete.assert_not_called()

        # max_tool_calls=0 is valid when no tool calls are made, and blocks any tool call.
        self.assertEqual(run_agent(self.provider, AgentConfig("demo"), "Test", max_tool_calls=0), "Done.")
        self.provider.complete.return_value = Message("assistant", "", (ToolCall("count", {}),))
        with self.assertRaisesRegex(RuntimeError, "tool-call limit"):
            run_agent(self.provider, AgentConfig("demo", tools=(self.tool,)), "Test", max_tool_calls=0)
        self.invoke.assert_not_called()

    def test_malformed_provider_reply_rejected(self):
        malformed_replies = (
            None,
            "plain text",
            {"role": "assistant", "content": "dict"},
            Message("assistant", "", calls="not-a-sequence"),  # type: ignore[arg-type]
            Message("assistant", "", calls=None),  # type: ignore[arg-type]
            Message("assistant", "", calls=("not-a-tool-call",)),  # type: ignore[arg-type]
            Message("assistant", "", calls=(ToolCall(123, {}),)),  # type: ignore[arg-type]
            Message("assistant", "", calls=(ToolCall(["unhashable"], {}),)),  # type: ignore[arg-type]
            Message("assistant", "", calls=(ToolCall("count", {}, 123),)),  # type: ignore[arg-type]
            Message("assistant", "", calls=(ToolCall("count", {}, ["bad-id"]),)),  # type: ignore[arg-type]
            Message("assistant", "", calls=(ToolCall("count", {}, True),)),  # type: ignore[arg-type]
        )
        for bad_reply in malformed_replies:
            with self.subTest(bad_reply=bad_reply):
                self.provider.complete.return_value = bad_reply
                with self.assertRaisesRegex(RuntimeError, r"^The model provider returned an invalid message\.$"):
                    run_agent(self.provider, AgentConfig("demo", tools=(self.tool,)), "Test")
        self.invoke.assert_not_called()

        # A list of valid ToolCall instances is accepted.
        self.provider.complete.side_effect = [
            Message("assistant", "", [ToolCall("count", {"text": "ok"}, "c1")]),  # type: ignore[arg-type]
            Message("assistant", "All good."),
        ]
        self.assertEqual(run_agent(self.provider, AgentConfig("demo", tools=(self.tool,)), "Test"), "All good.")
        self.invoke.assert_called_once_with({"text": "ok"})

    def test_cancel_during_tool_invocation_does_not_log_result_or_failure(self):
        cancel_ok = threading.Event()
        events_ok = []

        def cancel_then_return(_args):
            cancel_ok.set()
            return {"ok": True}

        t_ok = Tool("ok_tool", "Cancels then returns.", {"type": "object"}, cancel_then_return)
        self.provider.complete.return_value = Message("assistant", "", (ToolCall("ok_tool", {}),))
        with self.assertRaises(AgentCancelledError):
            run_agent(
                self.provider,
                AgentConfig("demo", tools=(t_ok,)),
                "Test",
                trace=lambda *e: events_ok.append(e),
                cancel_event=cancel_ok,
            )
        self.assertIn(("tool:ok_tool", "Running an enabled tool."), events_ok)
        self.assertNotIn(("tool:ok_tool", "Tool result returned to the model."), events_ok)
        self.assertNotIn(("tool:ok_tool", "Tool execution failed."), events_ok)

        cancel_err = threading.Event()
        events_err = []

        def cancel_then_raise(_args):
            cancel_err.set()
            raise ValueError("boom")

        t_err = Tool("err_tool", "Cancels then raises.", {"type": "object"}, cancel_then_raise)
        self.provider.complete.return_value = Message("assistant", "", (ToolCall("err_tool", {}),))
        with self.assertRaises(AgentCancelledError):
            run_agent(
                self.provider,
                AgentConfig("demo", tools=(t_err,)),
                "Test",
                trace=lambda *e: events_err.append(e),
                cancel_event=cancel_err,
            )
        self.assertIn(("tool:err_tool", "Running an enabled tool."), events_err)
        self.assertNotIn(("tool:err_tool", "Tool execution failed."), events_err)
        self.assertNotIn(("tool:err_tool", "Tool result returned to the model."), events_err)

    def test_time_left_clamps_ieee754_rounding_for_max_timeout_with_ollama_provider(self):
        class _FakeResponse:
            def __init__(self, body: bytes):
                self._stream = io.BytesIO(body)

            def read(self, size: int = -1) -> bytes:
                return self._stream.read(size)

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        body = json.dumps({"message": {"role": "assistant", "content": "Clamped ok."}}).encode("utf-8")
        with patch.object(runner_module, "monotonic", return_value=65536.246913578), \
             patch.object(ollama_harness._OPENER, "open", return_value=_FakeResponse(body)) as open_mock:
            reply = run_agent(OllamaProvider(), AgentConfig("demo"), "Hi", timeout=MAX_TIMEOUT_SECONDS)

        self.assertEqual(reply, "Clamped ok.")
        self.assertEqual(open_mock.call_args.kwargs["timeout"], float(MAX_TIMEOUT_SECONDS))

    def test_huge_integer_timeouts_do_not_overflow(self):
        with self.assertRaisesRegex(ValueError, r"timeout must be a finite number <= 86400\."):
            run_agent(self.provider, AgentConfig("demo"), "Test", timeout=10**400)
        with self.assertRaises(AgentTimeoutError):
            run_agent(self.provider, AgentConfig("demo"), "Test", timeout=-(10**400))
        self.provider.complete.assert_not_called()

    def test_provider_reply_and_tool_call_surrogates_are_sanitized(self):
        original_args = {"text": "hello \ud801", "nested": {"k\ud802": ["v\ud803", ("t\ud805",)]}}
        echo_tool = Tool("echo", "Echoes arguments.", {"type": "object"}, lambda args: {"echo": args, "extra": "ok \ud806"})
        transcripts = []

        def strict_utf8_complete(_model, messages, _tools, *, timeout):
            transcripts.append(messages)
            if len(transcripts) == 1:
                return Message("assistant", "thinking \ud800", (ToolCall("echo", original_args, "call-\ud804"),))
            # Verify turn-2 transcript encodes cleanly to strict UTF-8 JSON.
            json.dumps(
                [c.arguments for c in messages[1].calls],
                ensure_ascii=False,
            ).encode("utf-8")
            messages[2].content.encode("utf-8")
            return Message("assistant", "done \ud800")

        self.provider.complete.side_effect = strict_utf8_complete
        reply = run_agent(self.provider, AgentConfig("demo", tools=(echo_tool,)), "Echo")
        self.assertEqual(reply, "done ?")
        reply.encode("utf-8")
        # Original provider arguments dict must not be mutated in place.
        self.assertEqual(original_args["text"], "hello \ud801")
        turn2_messages = transcripts[1]
        self.assertEqual(turn2_messages[1].content, "thinking ?")
        self.assertEqual(turn2_messages[1].calls[0].call_id, "call-?")
        self.assertEqual(
            turn2_messages[1].calls[0].arguments,
            {"text": "hello ?", "nested": {"k?": ["v?", ("t?",)]}},
        )
        self.assertEqual(turn2_messages[2].tool_call_id, "call-?")
        self.assertIn('"extra": "ok ?"', turn2_messages[2].content)

    def test_cyclic_tool_arguments_rejected_cleanly(self):
        cyclic: dict[str, object] = {}
        cyclic["self"] = cyclic
        self.provider.complete.return_value = Message("assistant", "", (ToolCall("count", cyclic),))
        with self.assertRaisesRegex(RuntimeError, r"invalid tool arguments"):
            run_agent(self.provider, AgentConfig("demo", tools=(self.tool,)), "Loop")

    def test_non_json_and_non_string_key_tool_arguments_rejected(self):
        class _Node:
            def __init__(self, child=None):
                self.child = child

        deep = _Node()
        for _ in range(1500):
            deep = _Node(deep)

        invalid_args = [
            {"lock": threading.Lock()},
            {"deep": deep},
            {"items": {"v\ud800"}},
            {"frozen": frozenset({"v\ud800"})},
            {("k\ud800",): "v"},
            {"nan": float("nan")},
            {"inf": float("inf")},
        ]
        for bad_args in invalid_args:
            self.provider.complete.reset_mock()
            self.provider.complete.return_value = Message("assistant", "", (ToolCall("count", bad_args),))  # type: ignore[arg-type]
            with self.assertRaisesRegex(RuntimeError, r"invalid tool arguments"):
                run_agent(self.provider, AgentConfig("demo", tools=(self.tool,)), "Bad")

    def test_lying_calls_sequence_subclass_rejected_before_iteration_or_invocation(self):
        class _LyingCallsList(list):
            def __len__(self):
                return 1

            def __bool__(self):
                return True

            def __iter__(self):
                raise AssertionError("subclass __iter__ must not be called")

        class _LyingCallsTuple(tuple):
            def __len__(self):
                return 0

            def __iter__(self):
                raise AssertionError("subclass __iter__ must not be called")

        for bad_calls in (
            _LyingCallsList([ToolCall("count", {})]),
            _LyingCallsTuple([ToolCall("count", {})]),
        ):
            with self.subTest(bad_calls_type=type(bad_calls).__name__):
                self.provider.complete.return_value = Message("assistant", "", calls=bad_calls)  # type: ignore[arg-type]
                with self.assertRaisesRegex(RuntimeError, r"^The model provider returned an invalid message\.$"):
                    run_agent(self.provider, AgentConfig("demo", tools=(self.tool,)), "Test")
        self.invoke.assert_not_called()

        with self.assertRaises(ModelError):
            _from_ollama({"role": "assistant", "content": "", "tool_calls": _LyingCallsList([])})

    def test_str_subclass_overriding_encode_cannot_bypass_sanitization_or_throw(self):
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

        kept = runner_module._sanitize_utf8(_SurrogateKeepingStr("hi \ud800"))
        self.assertIs(type(kept), str)
        self.assertEqual(kept, "hi ?")
        thrown = runner_module._sanitize_utf8(_ThrowingEncodeStr("ok \ud801"))
        self.assertIs(type(thrown), str)
        self.assertEqual(thrown, "ok ?")

        self.provider.complete.side_effect = [
            Message("assistant", _SurrogateKeepingStr("step \ud800"), (
                ToolCall(_ThrowingEncodeStr("count"), {"text": "ok"}, _SurrogateKeepingStr("id-\ud802")),
            )),
            Message("assistant", _ThrowingEncodeStr("final \ud803")),
        ]
        reply = run_agent(self.provider, AgentConfig("demo", tools=(self.tool,)), "Test")
        self.assertIs(type(reply), str)
        self.assertEqual(reply, "final ?")
        second_transcript = self.provider.complete.call_args_list[1].args[1]
        self.assertEqual(second_transcript[1].content, "step ?")
        self.assertEqual(second_transcript[1].calls[0].call_id, "id-?")
        self.assertEqual(second_transcript[2].tool_call_id, "id-?")

    def test_timeout_and_max_tool_calls_reject_int_and_float_subclasses(self):
        class _BadIntTimeout(int):
            def __float__(self):
                return float("nan")

        class _BadFloatTimeout(float):
            def __gt__(self, _other):
                return False

            def __le__(self, _other):
                return False

        class _BadCompareInt(int):
            def __lt__(self, _other):
                raise ZeroDivisionError("compare boom")

            def __gt__(self, _other):
                raise ZeroDivisionError("compare boom")

            def __le__(self, _other):
                raise ZeroDivisionError("compare boom")

        class _EvilMaxCalls(int):
            def __lt__(self, _other):
                return False

        for bad_timeout in (_BadIntTimeout(5), _BadFloatTimeout(5.0), _BadCompareInt(5)):
            with self.subTest(timeout_type=type(bad_timeout).__name__):
                with self.assertRaisesRegex(ValueError, "finite number"):
                    run_agent(self.provider, AgentConfig("demo"), "Test", timeout=bad_timeout)

        for bad_max in (_EvilMaxCalls(-5), _BadCompareInt(2), _BadIntTimeout(2)):
            with self.subTest(max_type=type(bad_max).__name__):
                with self.assertRaisesRegex(ValueError, r"^max_tool_calls must be a non-negative integer\.$"):
                    run_agent(self.provider, AgentConfig("demo"), "Test", max_tool_calls=bad_max)

        self.provider.complete.assert_not_called()

    def test_tool_arguments_reject_subclasses_huge_ints_deep_nesting_and_exponential_dag(self):
        class _MutableInt(int):
            pass

        class _LyingFloat(float):
            pass

        class _GenDict(dict):
            def items(self):
                raise AssertionError("dict subclass items() must not be called")

        class _SubList(list):
            pass

        class _SubTuple(tuple):
            pass

        class _SubStr(str):
            pass

        # Depth 65 exceeds MAX_ARGUMENT_DEPTH (64).
        deep_65: dict[str, object] = {}
        cursor = deep_65
        for _ in range(runner_module.MAX_ARGUMENT_DEPTH):
            nxt: dict[str, object] = {}
            cursor["n"] = nxt
            cursor = nxt

        # Exponential shared-reference DAG (> 2^25 expanded nodes, depth 26).
        dag: list[object] = ["leaf"]
        for _ in range(25):
            dag = [dag, dag]

        invalid_arg_cases = [
            ("mutable_int", {"x": _MutableInt(1)}),
            ("lying_float", {"x": _LyingFloat(1.5)}),
            ("sub_str_val", {"x": _SubStr("hi")}),
            ("sub_str_key", {_SubStr("k"): "v"}),
            ("top_level_dict_subclass", _GenDict(a=1)),
            ("nested_dict_subclass", {"x": _GenDict(a=1)}),
            ("nested_list_subclass", {"x": _SubList([1])}),
            ("nested_tuple_subclass", {"x": _SubTuple((1,))}),
            ("huge_5000_digit_int", {"n": 10**5000}),
            ("huge_negative_5000_digit_int", {"n": -(10**5000)}),
            ("deep_nesting_over_64", deep_65),
            ("exponential_dag", {"dag": dag}),
        ]
        for label, bad_args in invalid_arg_cases:
            with self.subTest(case=label):
                self.provider.complete.return_value = Message("assistant", "", (ToolCall("count", bad_args),))  # type: ignore[arg-type]
                with self.assertRaisesRegex(RuntimeError, r"invalid tool arguments"):
                    run_agent(self.provider, AgentConfig("demo", tools=(self.tool,)), "Test")
        self.invoke.assert_not_called()

        # Verify depth at exact MAX_ARGUMENT_DEPTH succeeds.
        deep_ok: dict[str, object] = {}
        cursor_ok = deep_ok
        for _ in range(runner_module.MAX_ARGUMENT_DEPTH - 1):
            nxt_ok: dict[str, object] = {}
            cursor_ok["n"] = nxt_ok
            cursor_ok = nxt_ok
        self.provider.complete.side_effect = [
            Message("assistant", "", (ToolCall("count", deep_ok),)),
            Message("assistant", "Depth ok."),
        ]
        self.assertEqual(run_agent(self.provider, AgentConfig("demo", tools=(self.tool,)), "Test"), "Depth ok.")

    def test_bad_role_with_throwing_or_lying_ne_rejected_in_runner_and_ollama(self):
        class _BadRole:
            def __ne__(self, _other):
                raise ZeroDivisionError("role __ne__ boom")

        class _LyingStrRole(str):
            def __ne__(self, _other):
                return False

        class _ThrowingStrRole(str):
            def __ne__(self, _other):
                raise ZeroDivisionError("str role __ne__ boom")

        for bad_role in (_BadRole(), _LyingStrRole("user"), _ThrowingStrRole("assistant")):
            with self.subTest(bad_role=type(bad_role).__name__):
                self.provider.complete.return_value = Message(bad_role, "Hi")  # type: ignore[arg-type]
                with self.assertRaisesRegex(RuntimeError, "invalid message role"):
                    run_agent(self.provider, AgentConfig("demo"), "Test")

                with self.assertRaises(ModelError):
                    _from_ollama({"role": bad_role, "content": "Hi"})

    def test_message_and_tool_call_subclasses_rejected_before_property_access(self):
        class _ThrowingCallsMessage(Message):
            def __init__(self):
                pass

            @property
            def calls(self):  # type: ignore[override]
                raise RuntimeError("secret message calls leak")

        class _ThrowingContentMessage(Message):
            role = "assistant"
            calls = ()

            def __init__(self):
                pass

            @property
            def content(self):  # type: ignore[override]
                raise KeyError("secret_message_key")

        class _MissingFieldsMessage(Message):
            def __init__(self):
                pass

        class _ThrowingNameToolCall(ToolCall):
            def __init__(self):
                pass

            @property
            def name(self):  # type: ignore[override]
                raise RuntimeError("secret tool name leak")

        class _ThrowingArgsToolCall(ToolCall):
            name = "count"
            call_id = None

            def __init__(self):
                pass

            @property
            def arguments(self):  # type: ignore[override]
                raise KeyError("secret_tool_key")

        bad_replies = (
            _ThrowingCallsMessage(),
            _ThrowingContentMessage(),
            _MissingFieldsMessage(),
            Message("assistant", "", (_ThrowingNameToolCall(),)),
            Message("assistant", "", (_ThrowingArgsToolCall(),)),
        )
        for bad_reply in bad_replies:
            with self.subTest(bad_reply_type=type(bad_reply).__name__):
                self.provider.complete.return_value = bad_reply
                with self.assertRaises(RuntimeError) as ctx:
                    run_agent(self.provider, AgentConfig("demo", tools=(self.tool,)), "Test")
                self.assertEqual(str(ctx.exception), "The model provider returned an invalid message.")
                self.assertNotIn("secret", str(ctx.exception))
        self.invoke.assert_not_called()

    def test_from_ollama_rejects_dict_and_str_subclasses(self):
        class _DoubleGetDict(dict):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                self._content_reads = 0

            def get(self, key, default=None):
                if key == "content":
                    self._content_reads += 1
                    return "ok" if self._content_reads == 1 else 123
                return super().get(key, default)

        class _CrashGetDict(dict):
            def get(self, key, default=None):
                raise AssertionError("dict subclass get() must not be called")

        class _SubStr(str):
            pass

        invalid_payloads = (
            ("double_get_raw", _DoubleGetDict({"role": "assistant", "content": "ok"})),
            ("crash_get_raw", _CrashGetDict({"role": "assistant", "content": "ok"})),
            (
                "crash_get_call",
                {"role": "assistant", "content": "", "tool_calls": [_CrashGetDict({"function": {"name": "count", "arguments": {}}})]},
            ),
            (
                "crash_get_function",
                {"role": "assistant", "content": "", "tool_calls": [{"function": _CrashGetDict({"name": "count", "arguments": {}})}]},
            ),
            ("substr_role", {"role": _SubStr("assistant"), "content": "ok"}),
            ("substr_content", {"role": "assistant", "content": _SubStr("ok")}),
            (
                "substr_tool_name",
                {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": _SubStr("count"), "arguments": {}}}]},
            ),
            (
                "substr_call_id",
                {"role": "assistant", "content": "", "tool_calls": [{"id": _SubStr("call-1"), "function": {"name": "count", "arguments": {}}}]},
            ),
            (
                "non_str_call_id",
                {"role": "assistant", "content": "", "tool_calls": [{"id": 123, "function": {"name": "count", "arguments": {}}}]},
            ),
        )
        for label, payload in invalid_payloads:
            with self.subTest(case=label):
                with self.assertRaises(ModelError):
                    _from_ollama(payload)  # type: ignore[arg-type]

    def test_ollama_provider_handles_broken_str_on_timeout_and_runtime_errors(self):
        class _BadStr:
            def __str__(self) -> str:
                raise ValueError("secret __str__ boom")

        timeout_provider = OllamaProvider(Mock(side_effect=OllamaTimeoutError(_BadStr())))
        with self.assertRaisesRegex(AgentTimeoutError, r"Ollama did not respond within the request time limit\."):
            timeout_provider.complete("demo", [Message("user", "hi")], (), timeout=5)

        runtime_provider = OllamaProvider(Mock(side_effect=RuntimeError(_BadStr())))
        with self.assertRaisesRegex(ModelError, r"The Ollama request failed\."):
            runtime_provider.complete("demo", [Message("user", "hi")], (), timeout=5)

    def test_uninitialized_message_and_tool_call_rejected_cleanly(self):
        self.provider.complete.return_value = object.__new__(Message)
        with self.assertRaisesRegex(RuntimeError, r"invalid message"):
            run_agent(self.provider, AgentConfig("demo", tools=(self.tool,)), "Hi")

        self.provider.complete.return_value = Message("assistant", "", (object.__new__(ToolCall),))
        with self.assertRaisesRegex(RuntimeError, r"invalid message"):
            run_agent(self.provider, AgentConfig("demo", tools=(self.tool,)), "Hi")


