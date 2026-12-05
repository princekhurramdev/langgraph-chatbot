import json
import uuid

import pytest
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, AIMessageChunk
from langchain_core.outputs import ChatGenerationChunk


class FakeChatModel(GenericFakeChatModel):
    """Scripted chat model; bind_tools is a no-op so it works in tool loops.

    Streaming yields each scripted reply as one chunk, keeping tool calls
    (the base class drops them when streaming).
    """

    def bind_tools(self, tools, **kwargs):
        return self

    def _stream(self, messages, stop=None, run_manager=None, **kwargs):
        message = self._generate(messages, stop=stop, run_manager=run_manager, **kwargs).generations[0].message
        chunk = ChatGenerationChunk(
            message=AIMessageChunk(
                content=message.content,
                id=message.id,
                usage_metadata=getattr(message, "usage_metadata", None),
                tool_call_chunks=[
                    {"name": call["name"], "args": json.dumps(call["args"]), "id": call["id"], "index": index}
                    for index, call in enumerate(message.tool_calls or [])
                ],
            )
        )
        if run_manager:
            run_manager.on_llm_new_token(message.content if isinstance(message.content, str) else "", chunk=chunk)
        yield chunk


def tool_call_message(name, args, call_id="call_1"):
    return AIMessage(content="", tool_calls=[{"name": name, "args": args, "id": call_id}])


@pytest.fixture
def make_model():
    def _make(*responses):
        return FakeChatModel(messages=iter(responses))

    return _make


@pytest.fixture
def config():
    return {"configurable": {"thread_id": str(uuid.uuid4())}}


def pending_interrupt(graph, config):
    for task in graph.get_state(config).tasks:
        for pending in task.interrupts:
            return pending.value
    return None


@pytest.fixture(autouse=True)
def no_article_image_downloads(monkeypatch):
    """News runs look up each article's picture online; tests stay offline."""
    monkeypatch.setattr("src.langgraphagenticai.nodes.ai_news_node.find_article_image", lambda url: "")
