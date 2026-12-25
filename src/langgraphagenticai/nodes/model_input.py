"""Build what a chat node sends to the model: system prompt + custom instructions + recent history."""

from datetime import date

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.messages.utils import count_tokens_approximately, trim_messages

from src.langgraphagenticai.identity import IDENTITY_PROMPT

CHAT_SYSTEM_PROMPT = """You are a helpful, friendly assistant. Today's date is {today}.
Answer clearly and concisely, and use Markdown (short headings, lists, tables, code blocks) when it
makes the answer easier to read. If you are not sure about something, say so instead of guessing.
You cannot browse the web in this mode: for current events or live facts, say that your knowledge may
be out of date and suggest switching to Web search mode."""

STOPPED_TOOL_MESSAGE = (
    "This tool call was stopped by the user before it ran, so there is no result. "
    "Do not repeat it unless the user asks again."
)

INSTRUCTIONS_HEADER = (
    "The user set these custom instructions for this chat. Follow them unless they conflict "
    "with the rules above:"
)


def chat_system_prompt() -> str:
    """The plain-chat system prompt with today's date filled in."""
    return IDENTITY_PROMPT + CHAT_SYSTEM_PROMPT.format(today=date.today().isoformat())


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


def close_unanswered_tool_calls(messages):
    """
    Give every tool call that has no result a placeholder result.

    A run stopped after the model asked for a tool but before the tool ran (the user
    clicked Stop or switched chats) leaves a tool call with no answer in the saved chat.
    OpenAI rejects a conversation like that, so every later message in the chat would
    fail. Only the model input is patched; the saved conversation is untouched.
    """
    answered = {message.tool_call_id for message in messages if isinstance(message, ToolMessage)}
    if all(call["id"] in answered for message in messages if isinstance(message, AIMessage) for call in message.tool_calls):
        return list(messages)

    patched, index = [], 0
    while index < len(messages):
        message = messages[index]
        patched.append(message)
        index += 1
        if not isinstance(message, AIMessage):
            continue
        missing = [call for call in message.tool_calls if call["id"] not in answered]
        if missing:
            # Keep any results this call did get, then add placeholders before the next turn.
            while index < len(messages) and isinstance(messages[index], ToolMessage):
                patched.append(messages[index])
                index += 1
            patched += [ToolMessage(STOPPED_TOOL_MESSAGE, tool_call_id=call["id"], name=call["name"]) for call in missing]
    return patched


def build_model_input(messages, system_prompt=None, config=None, max_tokens=None):
    """System prompt (string or callable) + this chat's custom instructions + trimmed history."""
    prompt = system_prompt() if callable(system_prompt) else (system_prompt or "")
    instructions = ((config or {}).get("configurable", {}).get("instructions") or "").strip()
    if instructions:
        prompt = f"{prompt}\n\n{INSTRUCTIONS_HEADER}\n{instructions}".strip()
    history = trim_history(close_unanswered_tool_calls(messages), max_tokens)
    return [SystemMessage(content=prompt), *history] if prompt else history
