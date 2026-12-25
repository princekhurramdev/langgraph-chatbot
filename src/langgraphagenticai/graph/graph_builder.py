from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.prebuilt import tools_condition
from tavily import TavilyClient

from src.langgraphagenticai.nodes.ai_news_node import AINewsNode
from src.langgraphagenticai.nodes.approval_node import approve_tool_calls
from src.langgraphagenticai.nodes.basic_chatbot_node import BasicChatbotNode
from src.langgraphagenticai.nodes.chatbot_with_tool_node import ChatbotWithToolNode
from src.langgraphagenticai.paths import AINEWS_DIR
from src.langgraphagenticai.rag.retriever_tool import DOCS_SYSTEM_PROMPT, create_retriever_tool
from src.langgraphagenticai.state.state import NewsState, State
from src.langgraphagenticai.tools.search_tool import create_tool_node, get_tools, limit_tool, web_system_prompt


class GraphBuilder:
    """Builds and compiles the graph for one use case.

    Each build creates a fresh StateGraph, so use cases can use different
    state schemas. Pass a shared checkpointer to keep memory across rebuilds.
    `web_tools` and `tavily_client` can be injected (used by the tests).
    """

    def __init__(
        self,
        model,
        *,
        tavily_api_key=None,
        vector_store=None,
        ask_before_search=True,
        review_news=True,
        checkpointer=None,
        web_tools=None,
        tavily_client=None,
        news_output_dir=AINEWS_DIR,
        max_history_tokens=None,
        take_search=None,
    ):
        self.llm = model
        self.take_search = take_search  # None = searches are not limited
        self.tavily_api_key = tavily_api_key
        self.vector_store = vector_store
        self.ask_before_search = ask_before_search
        self.review_news = review_news
        self.checkpointer = checkpointer
        self.web_tools = web_tools
        self.tavily_client = tavily_client
        self.news_output_dir = news_output_dir
        self.max_history_tokens = max_history_tokens  # None = send the whole conversation

    def _require_tavily_key(self):
        if not self.tavily_api_key:
            raise ValueError("A Tavily API key is required for this use case.")

    def _tool_loop_graph(self, tools, system_prompt=None, require_approval=False):
        """chatbot -> (approve_search) -> tools -> chatbot ... until no tool calls."""
        graph = StateGraph(State)
        graph.add_node("chatbot", ChatbotWithToolNode(self.llm, system_prompt, self.max_history_tokens).create_chatbot(tools))
        graph.add_node("tools", create_tool_node(tools))
        graph.add_edge(START, "chatbot")

        if require_approval:
            graph.add_node("approve_search", approve_tool_calls, destinations=("tools", "chatbot"))
            graph.add_conditional_edges("chatbot", tools_condition, {"tools": "approve_search", END: END})
        else:
            graph.add_conditional_edges("chatbot", tools_condition)

        graph.add_edge("tools", "chatbot")
        return graph

    def basic_chatbot_build_graph(self):
        """START -> chatbot -> END"""
        graph = StateGraph(State)
        graph.add_node("chatbot", BasicChatbotNode(self.llm, max_history_tokens=self.max_history_tokens).process)
        graph.add_edge(START, "chatbot")
        graph.add_edge("chatbot", END)
        return graph

    def chatbot_with_tools_build_graph(self):
        """Web search chatbot, optionally asking the user before each search."""
        tools = self.web_tools
        if tools is None:
            self._require_tavily_key()
            tools = get_tools(self.tavily_api_key)
        if self.take_search:
            tools = [limit_tool(tool, self.take_search) for tool in tools]
        return self._tool_loop_graph(tools, system_prompt=web_system_prompt, require_approval=self.ask_before_search)

    def chat_with_docs_build_graph(self):
        """RAG chatbot: the LLM calls a retriever tool over the uploaded documents."""
        if self.vector_store is None:
            raise ValueError("Build a document index before using Chat with Docs.")
        tools = [create_retriever_tool(self.vector_store)]
        return self._tool_loop_graph(tools, system_prompt=DOCS_SYSTEM_PROMPT)

    def ai_news_build_graph(self):
        """fetch_news -> summarize_news -> (review_summary) -> save_result"""
        client = self.tavily_client
        if client is None:
            self._require_tavily_key()
            client = TavilyClient(api_key=self.tavily_api_key)
        node = AINewsNode(self.llm, client, output_dir=self.news_output_dir, take_search=self.take_search)

        graph = StateGraph(NewsState)
        graph.add_node("fetch_news", node.fetch_news)
        graph.add_node("summarize_news", node.summarize_news)
        graph.add_node("save_result", node.save_result)

        graph.add_edge(START, "fetch_news")
        graph.add_edge("fetch_news", "summarize_news")
        if self.review_news:
            graph.add_node("review_summary", node.review_summary, destinations=("save_result", END))
            graph.add_edge("summarize_news", "review_summary")
        else:
            graph.add_edge("summarize_news", "save_result")
        graph.add_edge("save_result", END)
        return graph

    def setup_graph(self, usecase: str):
        """
        Sets up and compiles the graph for the selected use case.
        """
        builders = {
            "Basic Chatbot": self.basic_chatbot_build_graph,
            "Chatbot with Web": self.chatbot_with_tools_build_graph,
            "AI News": self.ai_news_build_graph,
            "Chat with Docs": self.chat_with_docs_build_graph,
        }
        if usecase not in builders:
            raise ValueError(f"Unknown use case: {usecase}")

        graph = builders[usecase]()
        return graph.compile(checkpointer=self.checkpointer or InMemorySaver())
