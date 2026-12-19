from typing import Annotated, Any

from langchain_core.messages import AnyMessage
from langgraph.graph.message import add_messages
from typing_extensions import TypedDict


class State(TypedDict):
    """State shared by the chat graphs (basic, web, and docs)."""

    messages: Annotated[list[AnyMessage], add_messages]


class NewsState(TypedDict, total=False):
    """State for the AI News graph. Every intermediate value lives here."""

    messages: Annotated[list[AnyMessage], add_messages]
    frequency: str
    topic: str  # what to search for; empty means the default AI news topic
    news_data: list[dict[str, Any]]
    summary: str
    filename: str
    entry: str  # the saved file's date, YYYY-MM-DD
    status: str  # "saved" or "discarded"
