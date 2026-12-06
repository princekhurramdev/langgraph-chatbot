"""Build what a chat node sends to the model: system prompt + custom instructions + recent history."""

from datetime import date

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.messages.utils import count_tokens_approximately, trim_messages

CHAT_SYSTEM_PROMPT = """You are a helpful, friendly assistant. Today's date is {today}.
Answer clearly and concisely, and use Markdown (short headings, lists, tables, code blocks) when it
makes the answer easier to read. If you are not sure about something, say so instead of guessing.
You cannot browse the web in this mode: for current events or live facts, say that your knowledge may
be out of date and suggest switching to Web search mode."""

INSTRUCTIONS_HEADER = (
    "The user set these custom instructions for this chat. Follow them unless they conflict "
    "with the rules above:"
)


def chat_system_prompt() -> str:
    """The plain-chat system prompt with today's date filled in."""
    return CHAT_SYSTEM_PROMPT.format(today=date.today().isoformat())


def trim_history(messages, max_tokens):
    """
    Keep only the most recent messages that fit in about `max_tokens` tokens.

    The kept part always starts at a user message, so a tool call is never separated
    from its result. If the latest turn alone is over the limit it is still sent whole.
    Only the model input is trimmed; the saved conversation is untouched.
    """
    if not max_tokens or not messages:
        return list(messages)
    trimmed = trim_messages(
        messages,
        max_tokens=max_tokens,
        strategy="last",
        token_counter=count_tokens_approximately,
        start_on="human",
        allow_partial=False,
    )
    if trimmed:
        return trimmed
    for index in range(len(messages) - 1, -1, -1):
        if isinstance(messages[index], HumanMessage):
            return list(messages[index:])
    return list(messages)


def build_model_input(messages, system_prompt=None, config=None, max_tokens=None):
    """System prompt (string or callable) + this chat's custom instructions + trimmed history."""
    prompt = system_prompt() if callable(system_prompt) else (system_prompt or "")
    instructions = ((config or {}).get("configurable", {}).get("instructions") or "").strip()
    if instructions:
        prompt = f"{prompt}\n\n{INSTRUCTIONS_HEADER}\n{instructions}".strip()
    history = trim_history(messages, max_tokens)
    return [SystemMessage(content=prompt), *history] if prompt else history
