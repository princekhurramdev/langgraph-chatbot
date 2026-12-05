"""Human-in-the-loop approval for tool calls (used before web searches)."""

from langchain_core.messages import HumanMessage, ToolMessage
from langgraph.types import Command, interrupt

from src.langgraphagenticai.state.state import State

DECLINED_MESSAGE = (
    "The user declined this web search. Do not search again for this request. "
    "Answer now using the information you already have, including results from any "
    "earlier searches in this conversation; if there are none, answer from your own "
    "knowledge and say that no web search was performed."
)

# After the user approves one search, further searches for the same question run without
# asking again, up to this many in total; past that the user is asked once more.
MAX_SEARCHES_PER_APPROVAL = 4


def searches_since_question(messages) -> tuple[int, bool]:
    """(searches run since the user's last message, whether the user declined one)."""
    count, declined = 0, False
    for message in reversed(messages):
        if isinstance(message, HumanMessage):
            break
        if isinstance(message, ToolMessage):
            if message.content == DECLINED_MESSAGE:
                declined = True
            else:
                count += 1
    return count, declined


def approve_tool_calls(state: State) -> Command:
    """
    Pause the graph and ask the user to approve the pending tool calls.

    The UI resumes with Command(resume={"approved": bool}).
    Approve -> run the tools. Deny -> answer each tool call with a
    "declined" ToolMessage and send it back to the chatbot.
    """
    tool_calls = getattr(state["messages"][-1], "tool_calls", None) or []

    # One approval covers the whole question: skip asking if a search already ran for it.
    count, declined = searches_since_question(state["messages"][:-1])
    if count and not declined and count + len(tool_calls) <= MAX_SEARCHES_PER_APPROVAL:
        return Command(goto="tools")

    decision = interrupt(
        {
            "type": "tool_approval",
            "tool_calls": [{"name": call["name"], "args": call["args"]} for call in tool_calls],
        }
    )
    approved = decision.get("approved") if isinstance(decision, dict) else bool(decision)

    if approved:
        return Command(goto="tools")

    declined = [
        ToolMessage(content=DECLINED_MESSAGE, tool_call_id=call["id"], name=call["name"])
        for call in tool_calls
    ]
    return Command(goto="chatbot", update={"messages": declined})
