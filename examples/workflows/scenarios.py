"""Deterministic agent behavior. All inter-agent calls go through send()."""

from collections.abc import Awaitable, Callable

Send = Callable[[str, str], Awaitable[str]]
SCENARIOS = {
    "coordinator": ("race-engineer", "fuel"),
    "sequential": ("intake", "  improve   setup guide  "),
}
AGENTS = {
    "race-engineer": "Route a driver question to the specialist responsible.",
    "fuel-analyst": "Compute the range from sample fuel telemetry.",
    "pace-analyst": "Compare the last lap with the sample reference lap.",
    "intake": "Accept the brief and forward it for normalization.",
    "editor": "Normalize the brief before sending it to the publisher.",
    "publisher": "Publish the normalized brief as a release note.",
}


async def respond(agent: str, message: str, send: Send) -> str:
    if agent == "race-engineer":
        specialist = "pace-analyst" if message == "pace" else "fuel-analyst"
        finding = await send(specialist, message)
        return f"Engineer briefing from {specialist}: {finding}"
    if agent == "fuel-analyst":
        return f"Range: {int(11.4 / 2.5)} full laps at 2.5 L/lap."
    if agent == "pace-analyst":
        return "Last lap: 102.8 seconds, 0.6 seconds off the reference."
    if agent == "intake":
        return await send("editor", message)
    if agent == "editor":
        return await send("publisher", " ".join(message.split()).capitalize())
    if agent == "publisher":
        return f"Release note: {message}."
    raise ValueError("Unknown agent")
