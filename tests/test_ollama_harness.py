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

    def test_chat_message_validates_timeout_before_opening_request(self):
        with patch.object(ollama_harness._OPENER, "open") as mock_open:
            for bad_timeout in (float("nan"), float("inf"), float("-inf"), True, False, "5", None):
                with self.subTest(bad_timeout=bad_timeout):
                    with self.assertRaisesRegex(ValueError, "finite number"):
                        ollama_harness.chat_message("llama3.2", [], timeout=bad_timeout)  # type: ignore[arg-type]

            for non_positive in (0, -1, -0.05):
                with self.subTest(non_positive=non_positive):
                    with self.assertRaises(ollama_harness.OllamaTimeoutError):
                        ollama_harness.chat_message("llama3.2", [], timeout=non_positive)

            for huge_timeout in (ollama_harness.MAX_TIMEOUT_SECONDS + 1, 1e10, 1e308):
                with self.subTest(huge_timeout=huge_timeout):
                    with self.assertRaisesRegex(ValueError, r"^timeout must be a finite number <= 86400\.$"):
                        ollama_harness.chat_message("llama3.2", [], timeout=huge_timeout)

            mock_open.assert_not_called()

        body = json.dumps({"message": {"role": "assistant", "content": "ok"}}).encode("utf-8")
        with patch.object(ollama_harness._OPENER, "open", return_value=_FakeResponse(body)) as mock_open:
            msg = ollama_harness.chat_message("llama3.2", [], timeout=ollama_harness.MAX_TIMEOUT_SECONDS)
        self.assertEqual(msg["content"], "ok")
        self.assertEqual(mock_open.call_args.kwargs["timeout"], ollama_harness.MAX_TIMEOUT_SECONDS)

    def test_read_json_rejects_non_rfc_constants_and_deep_nesting(self):
        deeply_nested = (b"[" * 50_000) + (b"]" * 50_000)
        bad_payloads = (
            b'{"models": [NaN]}',
            b'{"models": [Infinity]}',
            b'{"models": [-Infinity]}',
            deeply_nested,
        )
        for body in bad_payloads:
            with self.subTest(endpoint="list_models", body=body[:32]):
                with patch.object(ollama_harness._OPENER, "open", return_value=_FakeResponse(body)):
                    with self.assertRaisesRegex(RuntimeError, r"^Ollama returned an unreadable model list\.$"):
                        ollama_harness.list_models()

        bad_chat_payloads = (
            b'{"message": {"role": "assistant", "content": NaN}}',
            b'{"message": {"role": "assistant", "content": Infinity}}',
            b'{"message": {"role": "assistant", "content": -Infinity}}',
            deeply_nested,
        )
        for body in bad_chat_payloads:
            with self.subTest(endpoint="chat_message", body=body[:32]):
                with patch.object(ollama_harness._OPENER, "open", return_value=_FakeResponse(body)):
                    with self.assertRaisesRegex(RuntimeError, r"^Ollama returned invalid JSON\.$"):
                        ollama_harness.chat_message("llama3.2", [])

    def test_chat_message_huge_integer_timeouts_do_not_overflow(self):
        with patch.object(ollama_harness._OPENER, "open") as mock_open:
            with self.assertRaisesRegex(ValueError, r"^timeout must be a finite number <= 86400\.$"):
                ollama_harness.chat_message("llama3.2", [], timeout=10**400)
            with self.assertRaises(ollama_harness.OllamaTimeoutError):
                ollama_harness.chat_message("llama3.2", [], timeout=-(10**400))
            mock_open.assert_not_called()

    def test_lone_surrogates_sanitized_in_read_json_chat_and_cli_main(self):
        nested_body = (
            b'{"message":{"role":"assistant","content":"hi \\ud800",'
            b'"tool_calls":[{"id":"c-\\ud800","function":{"name":"tool","arguments":{"\\ud801":"val \\ud802","items":["a \\ud803"]}}}]}}'
        )
        with patch.object(ollama_harness._OPENER, "open", return_value=_FakeResponse(nested_body)):
            message = ollama_harness.chat_message("llama3.2", [{"role": "user", "content": "hi"}])
        self.assertEqual(message["content"], "hi ?")
        self.assertEqual(message["tool_calls"][0]["id"], "c-?")
        self.assertEqual(
            message["tool_calls"][0]["function"]["arguments"],
            {"?": "val ?", "items": ["a ?"]},
        )

        # CLI main() prints sanitized UTF-8 to a strict UTF-8 stdout without UnicodeEncodeError.
        stdout_buf = io.BytesIO()
        strict_stdout = io.TextIOWrapper(stdout_buf, encoding="utf-8", errors="strict")
        reply_body = b'{"message":{"role":"assistant","content":"hi \\ud800"}}'
        with patch("sys.argv", ["ollama_harness.py", "--model", "llama3.2", "hello"]), \
             patch("sys.stdout", strict_stdout), \
             patch.object(ollama_harness._OPENER, "open", return_value=_FakeResponse(reply_body)):
            code = ollama_harness.main()
            strict_stdout.flush()
        self.assertEqual(code, 0)
        self.assertEqual(stdout_buf.getvalue().decode("utf-8"), "hi ?\n")

    def test_chat_message_rejects_int_and_float_timeout_subclasses(self):
        class _BadIntTimeout(int):
            def __float__(self):
                return float("nan")

        class _BadFloatTimeout(float):
            def __gt__(self, _other):
                return False

            def __le__(self, _other):
                return False

        class _BadCompareInt(int):
            def __gt__(self, _other):
                raise ZeroDivisionError("compare boom")

            def __le__(self, _other):
                raise ZeroDivisionError("compare boom")

        with patch.object(ollama_harness._OPENER, "open") as mock_open:
            for bad_timeout in (_BadIntTimeout(5), _BadFloatTimeout(5.0), _BadCompareInt(5)):
                with self.subTest(timeout_type=type(bad_timeout).__name__):
                    with self.assertRaisesRegex(ValueError, "finite number"):
                        ollama_harness.chat_message("llama3.2", [], timeout=bad_timeout)
            mock_open.assert_not_called()

    def test_sanitize_utf8_uses_base_str_encode(self):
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

        res1 = ollama_harness._sanitize_utf8(_SurrogateKeepingStr("hi \ud800"))
        self.assertIs(type(res1), str)
        self.assertEqual(res1, "hi ?")

        res2 = ollama_harness._sanitize_utf8(_ThrowingEncodeStr("bye \ud801"))
        self.assertIs(type(res2), str)
        self.assertEqual(res2, "bye ?")
