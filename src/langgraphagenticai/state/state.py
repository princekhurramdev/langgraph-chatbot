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
    news_data: list[dict[str, Any]]
    summary: str
    filename: str
    status: str  # "saved" once the summary is written
