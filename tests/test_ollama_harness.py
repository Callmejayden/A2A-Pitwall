import http.client
import io
import json
from unittest import TestCase
from unittest.mock import MagicMock, patch
from urllib.error import HTTPError, URLError
from urllib.request import Request

from backend.schemas import MODEL_TAG_PATTERN as SCHEMA_MODEL_TAG_PATTERN
from harness import ollama_harness


class _FakeResponse:
    def __init__(self, body: bytes):
        self._stream = io.BytesIO(body)

    def read(self, size: int = -1) -> bytes:
        return self._stream.read(size)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def _http_error(code: int, url: str = ollama_harness.CHAT_URL) -> HTTPError:
    err = HTTPError(url, code, "error", hdrs=http.client.HTTPMessage(), fp=io.BytesIO(b"err"))
    err.close = MagicMock(wraps=err.close)
    return err


class OllamaHarnessTests(TestCase):
    def test_model_tag_pattern_matches_backend_schema(self):
        self.assertEqual(ollama_harness.MODEL_TAG_PATTERN, SCHEMA_MODEL_TAG_PATTERN)

    def test_list_models_filters_strips_and_sorts_tags(self):
        payload = {
            "models": [
                {"model": "  llama3.2:latest  "},
                {"model": "   ", "name": "qwen2.5:7b-instruct"},
                {"name": "mistral/small:1.0"},
                {"model": "llama3.2:latest"},
                {"model": "-bad-leading-dash"},
                {"model": "has space"},
                {"model": "has\nnewline"},
                {"model": "a" * 201},
                {"model": 123},
                "not-a-dict",
            ]
        }
        with patch.object(ollama_harness._OPENER, "open", return_value=_FakeResponse(json.dumps(payload).encode())):
            self.assertEqual(
                ollama_harness.list_models(),
                ["llama3.2:latest", "mistral/small:1.0", "qwen2.5:7b-instruct"],
            )

    def test_list_models_oversized_response_rejected(self):
        oversized = b"x" * (ollama_harness.MAX_TAGS_BYTES + 1)
        with patch.object(ollama_harness._OPENER, "open", return_value=_FakeResponse(oversized)):
            with self.assertRaisesRegex(RuntimeError, "exceeded size limit"):
                ollama_harness.list_models()

    def test_list_models_errors(self):
        err = _http_error(503, f"{ollama_harness.OLLAMA_URL}/api/tags")
        with patch.object(ollama_harness._OPENER, "open", side_effect=err):
            with self.assertRaisesRegex(RuntimeError, "HTTP 503"):
                ollama_harness.list_models()
        err.close.assert_called_once()

        with patch.object(ollama_harness._OPENER, "open", side_effect=URLError(TimeoutError("timed out"))):
            with self.assertRaises(ollama_harness.OllamaTimeoutError):
                ollama_harness.list_models()

        with patch.object(ollama_harness._OPENER, "open", side_effect=TimeoutError("timed out")):
            with self.assertRaises(ollama_harness.OllamaTimeoutError):
                ollama_harness.list_models()

        with patch.object(ollama_harness._OPENER, "open", side_effect=http.client.RemoteDisconnected("closed")):
            with self.assertRaisesRegex(RuntimeError, "Could not list models"):
                ollama_harness.list_models()

        with patch.object(ollama_harness._OPENER, "open", return_value=_FakeResponse(b"not-json")):
            with self.assertRaisesRegex(RuntimeError, "unreadable model list"):
                ollama_harness.list_models()

        with patch.object(ollama_harness._OPENER, "open", return_value=_FakeResponse(b'{"models": "nope"}')):
            with self.assertRaisesRegex(RuntimeError, "did not return a model list"):
                ollama_harness.list_models()

    def test_no_redirect_handler_blocks_redirects(self):
        handlers = ollama_harness._OPENER.handlers
        # Passing ProxyHandler({}) to build_opener suppresses the default env-reading ProxyHandler.
        self.assertFalse(any(isinstance(h, ollama_harness.ProxyHandler) for h in handlers))
        self.assertTrue(any(isinstance(h, ollama_harness._NoRedirectHandler) for h in handlers))

        handler = ollama_harness._NoRedirectHandler()
        fp = MagicMock()
        with self.assertRaisesRegex(URLError, "Redirects are not allowed"):
            handler.redirect_request(Request(ollama_harness.CHAT_URL), fp, 302, "Found", {}, "http://example.com")
        fp.close.assert_called_once()

    def test_chat_message_and_chat_happy_path(self):
        body = json.dumps({"message": {"role": "assistant", "content": "Hello!"}}).encode("utf-8")
        with patch.object(ollama_harness._OPENER, "open", return_value=_FakeResponse(body)) as mock_open:
            reply = ollama_harness.chat("llama3.2", "Hi", system="Be concise.")
        self.assertEqual(reply, "Hello!")
        req = mock_open.call_args.args[0]
        sent = json.loads(req.data.decode("utf-8"))
        self.assertEqual(sent["model"], "llama3.2")
        self.assertEqual(sent["messages"][0], {"role": "system", "content": "Be concise."})
        self.assertEqual(sent["messages"][1], {"role": "user", "content": "Hi"})
        self.assertFalse(sent["stream"])

    def test_chat_message_rejects_nan_payload(self):
        with self.assertRaises(ValueError):
            ollama_harness.chat_message("llama3.2", [{"role": "user", "content": float("nan")}])

    def test_chat_message_oversized_response_rejected(self):
        oversized = b"x" * (ollama_harness.MAX_CHAT_BYTES + 1)
        with patch.object(ollama_harness._OPENER, "open", return_value=_FakeResponse(oversized)):
            with self.assertRaisesRegex(RuntimeError, "exceeded size limit"):
                ollama_harness.chat_message("llama3.2", [{"role": "user", "content": "hi"}])

    def test_chat_message_errors_close_http_error_and_hide_raw_reason(self):
        err404 = _http_error(404)
        with patch.object(ollama_harness._OPENER, "open", side_effect=err404):
            with self.assertRaisesRegex(RuntimeError, "404"):
                ollama_harness.chat_message("missing-model", [])
        err404.close.assert_called_once()

        err500 = _http_error(500)
        with patch.object(ollama_harness._OPENER, "open", side_effect=err500):
            with self.assertRaisesRegex(RuntimeError, "HTTP 500"):
                ollama_harness.chat_message("llama3.2", [])
        err500.close.assert_called_once()

        with patch.object(ollama_harness._OPENER, "open", side_effect=URLError(TimeoutError("read timed out"))):
            with self.assertRaises(ollama_harness.OllamaTimeoutError):
                ollama_harness.chat_message("llama3.2", [])

        with patch.object(ollama_harness._OPENER, "open", side_effect=URLError("internal-secret-socket-info")):
            with self.assertRaises(RuntimeError) as ctx:
                ollama_harness.chat_message("llama3.2", [])
            self.assertNotIn("internal-secret-socket-info", str(ctx.exception))

        with patch.object(ollama_harness._OPENER, "open", side_effect=http.client.BadStatusLine("bad")):
            with self.assertRaisesRegex(RuntimeError, "Could not connect to local Ollama"):
                ollama_harness.chat_message("llama3.2", [])

        with patch.object(ollama_harness._OPENER, "open", return_value=_FakeResponse(b"{bad")):
            with self.assertRaisesRegex(RuntimeError, "invalid JSON"):
                ollama_harness.chat_message("llama3.2", [])

        with patch.object(ollama_harness._OPENER, "open", return_value=_FakeResponse(b'{"message": "bad"}')):
            with self.assertRaisesRegex(RuntimeError, "invalid assistant message"):
                ollama_harness.chat_message("llama3.2", [])

    def test_chat_rejects_non_string_content(self):
        body = json.dumps({"message": {"role": "assistant", "content": None}}).encode("utf-8")
        with patch.object(ollama_harness._OPENER, "open", return_value=_FakeResponse(body)):
            with self.assertRaisesRegex(RuntimeError, "assistant text"):
                ollama_harness.chat("llama3.2", "Hi")

    def test_cli_main_strips_model_and_prompt(self):
        with patch("sys.argv", ["ollama_harness.py", "--model", "  llama3.2  ", "  hello world  "]), \
             patch.object(ollama_harness, "chat", return_value="ok") as mock_chat, \
             patch("builtins.print") as mock_print:
            code = ollama_harness.main()
        self.assertEqual(code, 0)
        mock_chat.assert_called_once_with("llama3.2", "hello world")
        mock_print.assert_called_once_with("ok")
