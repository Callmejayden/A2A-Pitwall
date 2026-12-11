"""Deterministic agent behavior. All inter-agent calls go through send()."""

from collections.abc import Awaitable, Callable

Send = Callable[[str, str], Awaitable[str]]
SCENARIOS = {
    "sequential": ("intake", "  improve   setup guide  "),
}
AGENTS = {
    "intake": "Accept the brief and forward it for normalization.",
    "editor": "Normalize the brief before sending it to the publisher.",
    "publisher": "Publish the normalized brief as a release note.",
}


async def respond(agent: str, message: str, send: Send) -> str:
    if agent == "intake":
        return await send("editor", message)
    if agent == "editor":
        return await send("publisher", " ".join(message.split()).capitalize())
    if agent == "publisher":
        return f"Release note: {message}."
    raise ValueError("Unknown agent")
