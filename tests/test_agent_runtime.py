import json
from unittest import TestCase
from unittest.mock import Mock

from agent_runtime.contracts import Message, Skill, Tool, ToolCall
from agent_runtime.runner import AgentConfig, run_agent
from backend.integrations.ollama import OllamaProvider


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
        self.assertEqual(tools, (self.tool,))
        self.assertEqual(transcript[0].content, "Answer clearly.\n\nSkill: brief\nBe brief.")
        self.assertEqual(transcript[-1].tool_call_id, "call-1")
        self.assertEqual(json.loads(transcript[-1].content), {"words": 2})
        self.assertIn(("tool:count", "Tool result returned to the model."), events)
        self.assertNotIn("hello there", str(events))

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

    def test_tool_errors_hide_handler_payloads(self):
        self.invoke.side_effect = ValueError("internal argument detail")
        self.provider.complete.return_value = Message("assistant", "", (ToolCall("count", {}),))
        with self.assertRaisesRegex(RuntimeError, r"^Tool count failed\.$"):
            run_agent(self.provider, AgentConfig("demo", tools=(self.tool,)), "Test")

    def test_unexpected_provider_errors_hide_payloads(self):
        self.provider.complete.side_effect = RuntimeError("secret prompt content")
        with self.assertRaisesRegex(RuntimeError, r"^The model provider failed to respond\.$"):
            run_agent(self.provider, AgentConfig("demo"), "Test")

    def test_expired_budget_does_not_call_provider(self):
        with self.assertRaisesRegex(RuntimeError, "time limit"):
            run_agent(self.provider, AgentConfig("demo"), "Test", timeout=0)
        self.provider.complete.assert_not_called()

    def test_ollama_serializes_tool_calls_and_results(self):
        request = Mock(side_effect=[
            {"role": "assistant", "content": "", "tool_calls": [
                {"function": {"name": "count", "arguments": {"text": "hello there"}}},
            ]},
            {"role": "assistant", "content": "Two words."},
        ])
        result = run_agent(OllamaProvider(request), AgentConfig("demo", tools=(self.tool,)), "Count")
        self.assertEqual(result, "Two words.")
        _, messages = request.call_args.args
        self.assertEqual(messages[-2]["tool_calls"][0]["function"]["name"], "count")
        self.assertEqual(messages[-1]["tool_name"], "count")
        self.assertEqual(request.call_args.kwargs["tools"][0]["function"]["parameters"], {"type": "object"})
