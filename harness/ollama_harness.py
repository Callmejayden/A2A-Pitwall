"""Send a single text prompt to the local Ollama chat API."""

import argparse
import json
import sys
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

OLLAMA_URL = "http://127.0.0.1:11434"
CHAT_URL = f"{OLLAMA_URL}/api/chat"


def list_models() -> list[str]:
    """Return the model tags installed in the local Ollama service."""
    try:
        with urlopen(f"{OLLAMA_URL}/api/tags", timeout=3) as response:
            result = json.load(response)
    except (URLError, TimeoutError) as exc:
        raise RuntimeError("Could not list models. Check that local Ollama is running.") from exc
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RuntimeError("Ollama returned an unreadable model list.") from exc

    models = result.get("models") if isinstance(result, dict) else None
    if not isinstance(models, list):
        raise RuntimeError("Ollama did not return a model list.")

    tags = set()
    for model in models:
        if isinstance(model, dict):
            tag = model.get("model") or model.get("name")
            if isinstance(tag, str) and 0 < len(tag) <= 200:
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
    payload = {"model": model, "messages": messages, "stream": False}
    if tools:
        payload["tools"] = tools
    request = Request(
        CHAT_URL,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )

    try:
        with urlopen(request, timeout=timeout) as response:
            result = json.load(response)
    except HTTPError as exc:
        if exc.code == 404:
            raise RuntimeError(f"Ollama returned 404. Check that model {model!r} is installed.") from exc
        raise RuntimeError(f"Ollama returned HTTP {exc.code}.") from exc
    except TimeoutError as exc:
        raise RuntimeError("Ollama did not respond within the request time limit.") from exc
    except URLError as exc:
        raise RuntimeError(f"Could not connect to local Ollama. Check that it is running. ({exc.reason})") from exc
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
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
    if not args.model.strip() or not args.prompt.strip():
        parser.error("model and prompt must contain text")

    try:
        print(chat(args.model, args.prompt))
    except RuntimeError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
