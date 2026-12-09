"""Small default registrations. Application hosts can substitute their own."""

from agent_runtime.contracts import Skill, Tool


def text_stats(arguments: dict[str, object]) -> dict[str, int]:
    text = arguments.get("text")
    if set(arguments) != {"text"} or not isinstance(text, str) or len(text) > 8000:
        raise ValueError("text_stats requires one text field with at most 8,000 characters.")
    return {"characters": len(text), "words": len(text.split())}


DEFAULT_TOOLS = (
    Tool(
        name="text_stats",
        description="Count the characters and whitespace-delimited words in a string.",
        parameters={
            "type": "object",
            "properties": {"text": {"type": "string", "maxLength": 8000}},
            "required": ["text"],
            "additionalProperties": False,
        },
        invoke=text_stats,
    ),
)

DEFAULT_SKILLS = (
    Skill(
        name="concise-response",
        description="Lead with the answer and keep supporting details brief.",
        instructions="Lead with the answer. Include only supporting details necessary to the user's question.",
    ),
)
