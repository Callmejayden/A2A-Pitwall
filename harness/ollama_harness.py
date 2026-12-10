"""Send a single text prompt to the local Ollama chat API."""

import argparse
import http.client
import json
import math
import re
import sys
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

OLLAMA_URL = "http://127.0.0.1:11434"
CHAT_URL = f"{OLLAMA_URL}/api/chat"
MAX_TAGS_BYTES = 1_048_576
MAX_CHAT_BYTES = 2_097_152
MAX_TIMEOUT_SECONDS = 86_400
MODEL_TAG_PATTERN = r"^[a-zA-Z0-9][a-zA-Z0-9_.:/-]{0,199}$"
_MODEL_TAG_RE = re.compile(MODEL_TAG_PATTERN)


class OllamaTimeoutError(RuntimeError):
    """Local Ollama did not respond within the request time limit."""


class _NoRedirectHandler(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if fp is not None:
            fp.close()
        raise URLError("Redirects are not allowed.")


_OPENER = build_opener(ProxyHandler({}), _NoRedirectHandler())


def _reject_json_constant(_constant: str) -> Any:
    raise ValueError("Invalid JSON constant.")


def _sanitize_utf8(text: str) -> str:
    return str.encode(text, "utf-8", errors="replace").decode("utf-8")


def _sanitize_json_strings(value: Any) -> Any:
    if isinstance(value, str):
        return _sanitize_utf8(value)
    if not isinstance(value, (dict, list)):
        return value

    stack: list[Any] = [value]
    while stack:
        current = stack.pop()
        if isinstance(current, list):
            for index, item in enumerate(current):
                if isinstance(item, str):
                    current[index] = _sanitize_utf8(item)
                elif isinstance(item, (dict, list)):
                    stack.append(item)
        elif isinstance(current, dict):
            rebuilt: list[tuple[Any, Any]] | None = None
            for index, (key, item) in enumerate(current.items()):
                new_key = _sanitize_utf8(key) if isinstance(key, str) else key
                if isinstance(item, str):
                    new_item = _sanitize_utf8(item)
                else:
                    new_item = item
                    if isinstance(item, (dict, list)):
                        stack.append(item)
                if rebuilt is not None:
                    rebuilt.append((new_key, new_item))
                elif new_key != key:
                    rebuilt = list(current.items())[:index]
                    rebuilt.append((new_key, new_item))
                elif new_item is not item:
                    current[key] = new_item
            if rebuilt is not None:
                current.clear()
                current.update(rebuilt)
    return value


def _read_json(response: Any, max_bytes: int) -> Any:
    raw = response.read(max_bytes + 1)
    if len(raw) > max_bytes:
        raise RuntimeError("Ollama response exceeded size limit.")
    parsed = json.loads(raw.decode("utf-8"), parse_constant=_reject_json_constant)
    return _sanitize_json_strings(parsed)


def list_models() -> list[str]:
    """Return the model tags installed in the local Ollama service."""
    try:
        with _OPENER.open(f"{OLLAMA_URL}/api/tags", timeout=3) as response:
            result = _read_json(response, MAX_TAGS_BYTES)
    except HTTPError as exc:
        try:
            raise RuntimeError(f"Ollama returned HTTP {exc.code}.") from exc
        finally:
            exc.close()
    except TimeoutError as exc:
        raise OllamaTimeoutError("Ollama did not respond within the request time limit.") from exc
    except URLError as exc:
        if isinstance(exc.reason, TimeoutError):
            raise OllamaTimeoutError("Ollama did not respond within the request time limit.") from exc
        raise RuntimeError("Could not list models. Check that local Ollama is running.") from exc
    except (http.client.HTTPException, OSError) as exc:
        raise RuntimeError("Could not list models. Check that local Ollama is running.") from exc
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError, ValueError) as exc:
        raise RuntimeError("Ollama returned an unreadable model list.") from exc

    models = result.get("models") if isinstance(result, dict) else None
    if not isinstance(models, list):
        raise RuntimeError("Ollama did not return a model list.")

    tags = set()
    for model in models:
        if isinstance(model, dict):
            raw_tag = model.get("model")
            if not isinstance(raw_tag, str) or not raw_tag.strip():
                raw_tag = model.get("name")
            if isinstance(raw_tag, str):
                tag = raw_tag.strip()
                if _MODEL_TAG_RE.fullmatch(tag):
                    tags.add(tag)
    return sorted(tags)


def chat(model: str, prompt: str, *, system: str = "") -> str:
    """Return the assistant text for one non-streaming turn."""
    messages = [{"role": "user", "content": prompt}]
    if system:
        messages.insert(0, {"role": "system", "content": system})

    message = chat_message(model, messages)
    content = message.get("content")
    if not isinstance(content, str):
        raise RuntimeError("Ollama's response did not contain assistant text.")
    return content


def chat_message(
    model: str,
    messages: list[dict[str, Any]],
    *,
    tools: list[dict[str, Any]] | None = None,
    timeout: float = 120,
) -> dict[str, Any]:
    """Make a non-streaming Ollama request, optionally advertising tools."""
    if type(timeout) not in (int, float):
        raise ValueError("timeout must be a finite number.")
    if type(timeout) is float and not math.isfinite(timeout):
        raise ValueError("timeout must be a finite number.")
    if timeout > MAX_TIMEOUT_SECONDS:
        raise ValueError(f"timeout must be a finite number <= {MAX_TIMEOUT_SECONDS}.")
    if timeout <= 0:
        raise OllamaTimeoutError("Ollama did not respond within the request time limit.")
    timeout_seconds = float(timeout)

    payload: dict[str, Any] = {"model": model, "messages": messages, "stream": False}
    if tools:
        payload["tools"] = tools
    request = Request(
        CHAT_URL,
        data=json.dumps(payload, allow_nan=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )

    try:
        with _OPENER.open(request, timeout=timeout_seconds) as response:
            result = _read_json(response, MAX_CHAT_BYTES)
    except HTTPError as exc:
        try:
            if exc.code == 404:
                raise RuntimeError(f"Ollama returned 404. Check that model {model!r} is installed.") from exc
            raise RuntimeError(f"Ollama returned HTTP {exc.code}.") from exc
        finally:
            exc.close()
    except TimeoutError as exc:
        raise OllamaTimeoutError("Ollama did not respond within the request time limit.") from exc
    except URLError as exc:
        if isinstance(exc.reason, TimeoutError):
            raise OllamaTimeoutError("Ollama did not respond within the request time limit.") from exc
        raise RuntimeError("Could not connect to local Ollama. Check that it is running.") from exc
    except (http.client.HTTPException, OSError) as exc:
        raise RuntimeError("Could not connect to local Ollama. Check that it is running.") from exc
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError, ValueError) as exc:
        raise RuntimeError("Ollama returned invalid JSON.") from exc

    message = result.get("message") if isinstance(result, dict) else None
    if not isinstance(message, dict):
        raise RuntimeError("Ollama returned an invalid assistant message.")
    return message


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", required=True, help="An installed Ollama model tag")
    parser.add_argument("prompt", help="Text to send to the model")
    args = parser.parse_args()
    model = args.model.strip()
    prompt = args.prompt.strip()
    if not model or not prompt:
        parser.error("model and prompt must contain text")

    try:
        print(_sanitize_utf8(chat(model, prompt)))
    except RuntimeError as exc:
        print(f"Error: {_sanitize_utf8(str(exc))}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
