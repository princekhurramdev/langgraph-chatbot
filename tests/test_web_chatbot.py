from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.tools import tool
from langgraph.types import Command

from src.langgraphagenticai.graph.graph_builder import GraphBuilder
from src.langgraphagenticai.nodes.approval_node import DECLINED_MESSAGE
from tests.conftest import pending_interrupt, tool_call_message


def make_search_tool(calls):
    @tool("tavily_search")
    def fake_search(query: str) -> str:
        """Fake web search."""
        calls.append(query)
        return f"results for {query}"

    return fake_search


def build(model, calls, ask_before_search=True):
    return GraphBuilder(
        model, web_tools=[make_search_tool(calls)], ask_before_search=ask_before_search
    ).setup_graph("Chatbot with Web")


def test_search_pauses_for_approval_then_runs(make_model, config):
    calls = []
    model = make_model(tool_call_message("tavily_search", {"query": "langgraph"}), AIMessage("final answer"))
    graph = build(model, calls)

    graph.invoke({"messages": [HumanMessage("what is langgraph?")]}, config)
    payload = pending_interrupt(graph, config)
    assert payload["type"] == "tool_approval"
    assert payload["tool_calls"][0]["args"] == {"query": "langgraph"}
    assert calls == []  # nothing searched before approval

    result = graph.invoke(Command(resume={"approved": True}), config)
    assert calls == ["langgraph"]
    assert any(isinstance(m, ToolMessage) and "results for langgraph" in m.content for m in result["messages"])
    assert result["messages"][-1].content == "final answer"
    assert pending_interrupt(graph, config) is None


def test_denied_search_returns_to_chatbot_without_searching(make_model, config):
    calls = []
    model = make_model(tool_call_message("tavily_search", {"query": "news"}), AIMessage("answer without search"))
    graph = build(model, calls)

    graph.invoke({"messages": [HumanMessage("latest news?")]}, config)
    result = graph.invoke(Command(resume={"approved": False}), config)

    assert calls == []
    tool_messages = [m for m in result["messages"] if isinstance(m, ToolMessage)]
    assert len(tool_messages) == 1 and tool_messages[0].content == DECLINED_MESSAGE
    assert result["messages"][-1].content == "answer without search"


def test_without_approval_search_runs_straight_through(make_model, config):
    calls = []
    model = make_model(tool_call_message("tavily_search", {"query": "x"}), AIMessage("done"))
    graph = build(model, calls, ask_before_search=False)

    result = graph.invoke({"messages": [HumanMessage("hi")]}, config)
    assert calls == ["x"]
    assert result["messages"][-1].content == "done"


def test_basic_chatbot_keeps_memory_on_thread(make_model, config):
    graph = GraphBuilder(make_model(AIMessage("hello"), AIMessage("again"))).setup_graph("Basic Chatbot")
    graph.invoke({"messages": [HumanMessage("hi")]}, config)
    result = graph.invoke({"messages": [HumanMessage("hi again")]}, config)
    assert [m.content for m in result["messages"]] == ["hi", "hello", "hi again", "again"]


def test_web_chatbot_sends_answer_format_prompt_with_todays_date():
    from datetime import date

    from langchain_core.messages import SystemMessage

    from src.langgraphagenticai.nodes.chatbot_with_tool_node import ChatbotWithToolNode
    from src.langgraphagenticai.tools.search_tool import web_system_prompt

    class RecordingLLM:
        def __init__(self):
            self.seen = None

        def bind_tools(self, tools):
            return self

        def invoke(self, messages):
            self.seen = messages
            return AIMessage("ok")

    llm = RecordingLLM()
    node = ChatbotWithToolNode(llm, web_system_prompt).create_chatbot([])
    node({"messages": [HumanMessage("latest langgraph version?")]}, {})

    system = llm.seen[0]
    assert isinstance(system, SystemMessage)
    assert date.today().isoformat() in system.content
    assert "### Sources" in system.content
    assert llm.seen[1].content == "latest langgraph version?"
