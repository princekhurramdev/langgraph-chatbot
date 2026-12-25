from datetime import date

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage

from src.langgraphagenticai.graph.graph_builder import GraphBuilder
from src.langgraphagenticai.nodes.model_input import build_model_input, trim_history
from tests.conftest import tool_call_message


class RecordingModel:
    """Remembers what each call received; replies with a fixed message."""

    def __init__(self):
        self.calls = []

    def bind_tools(self, tools):
        return self

    def invoke(self, messages, *args, **kwargs):
        self.calls.append(messages)
        return AIMessage("ok")


def long_chat(turns, words=200):
    messages = []
    for index in range(turns):
        messages += [HumanMessage(f"question {index} " + "word " * words), AIMessage(f"answer {index} " + "word " * words)]
    return messages


def test_short_history_is_sent_whole():
    messages = long_chat(2, words=5)
    assert trim_history(messages, 12000) == messages
    assert trim_history(messages, None) == messages


def test_long_history_keeps_the_latest_turns_starting_at_a_user_message():
    messages = long_chat(40) + [HumanMessage("latest question")]
    trimmed = trim_history(messages, 2000)
    assert len(trimmed) < len(messages)
    assert isinstance(trimmed[0], HumanMessage)
    assert trimmed[-1].content == "latest question"


def test_trimming_never_splits_a_tool_call_from_its_result():
    messages = long_chat(10) + [
        HumanMessage("search please"),
        tool_call_message("tavily_search", {"query": "x"}),
        ToolMessage("result " * 50, tool_call_id="call_1", name="tavily_search"),
    ]
    trimmed = trim_history(messages, 600)
    assert isinstance(trimmed[0], HumanMessage)
    assert [type(m) for m in trimmed[-3:]] == [HumanMessage, AIMessage, ToolMessage]


def test_an_oversized_latest_turn_is_still_sent():
    messages = long_chat(3) + [HumanMessage("huge " * 5000)]
    trimmed = trim_history(messages, 100)
    assert trimmed == [messages[-1]]


def test_system_prompt_and_custom_instructions():
    config = {"configurable": {"instructions": "Answer in Urdu."}}
    built = build_model_input([HumanMessage("hi")], lambda: "Base prompt.", config)
    assert isinstance(built[0], SystemMessage)
    assert built[0].content.startswith("Base prompt.") and "Answer in Urdu." in built[0].content
    assert build_model_input([HumanMessage("hi")]) == [HumanMessage("hi")]


def test_basic_chatbot_sends_dated_system_prompt_instructions_and_trimmed_history(config):
    model = RecordingModel()
    graph = GraphBuilder(model, max_history_tokens=500).setup_graph("Basic Chatbot")
    config["configurable"]["instructions"] = "Be brief."
    for index in range(6):
        graph.invoke({"messages": [HumanMessage(f"message {index} " + "word " * 150)]}, config)

    sent = model.calls[-1]
    assert isinstance(sent[0], SystemMessage)
    assert date.today().isoformat() in sent[0].content and "Be brief." in sent[0].content
    assert len(sent) - 1 < 11  # older turns were left out of the model input...
    assert len(graph.get_state(config).values["messages"]) == 12  # ...but the saved chat keeps them all


def test_an_unanswered_tool_call_gets_a_placeholder_result():
    """A run stopped between a tool call and its result must not break the next model call."""
    messages = [
        HumanMessage("search please"),
        tool_call_message("search_documents", {"query": "x"}),
        HumanMessage("never mind, just say hi"),
    ]
    built = build_model_input(messages)
    assert [type(m) for m in built] == [HumanMessage, AIMessage, ToolMessage, HumanMessage]
    assert built[2].tool_call_id == "call_1" and built[2].name == "search_documents"
    assert messages[2].content == "never mind, just say hi" and len(messages) == 3  # saved history untouched


def test_answered_tool_calls_are_left_alone():
    messages = [
        HumanMessage("search please"),
        tool_call_message("tavily_search", {"query": "x"}),
        ToolMessage("result", tool_call_id="call_1", name="tavily_search"),
        AIMessage("answer"),
    ]
    assert build_model_input(messages) == messages


def test_a_chat_stopped_before_its_tool_ran_still_answers(config):
    """Simulates Stop after the chatbot asked for a tool but before the tool node ran."""
    model = RecordingModel()
    from langchain_core.tools import tool

    @tool("tavily_search")
    def fake_search(query: str) -> str:
        """Fake web search."""
        return "result"

    graph = GraphBuilder(model, web_tools=[fake_search], ask_before_search=False).setup_graph("Chatbot with Web")
    graph.update_state(
        config,
        {"messages": [HumanMessage("search please"), tool_call_message("tavily_search", {"query": "x"})]},
        as_node="chatbot",
    )
    graph.invoke({"messages": [HumanMessage("just say hi")]}, config)

    sent = model.calls[-1]
    tool_ids = {m.tool_call_id for m in sent if isinstance(m, ToolMessage)}
    assert tool_ids == {"call_1"}


def test_every_mode_knows_its_name():
    from src.langgraphagenticai.nodes.model_input import chat_system_prompt
    from src.langgraphagenticai.rag.retriever_tool import DOCS_SYSTEM_PROMPT
    from src.langgraphagenticai.tools.search_tool import web_system_prompt

    for prompt in (chat_system_prompt(), web_system_prompt(), DOCS_SYSTEM_PROMPT):
        assert prompt.startswith("Your name is LangGraph AI.")
