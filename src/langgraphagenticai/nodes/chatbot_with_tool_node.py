from langchain_core.runnables import RunnableConfig

from src.langgraphagenticai.nodes.model_input import build_model_input
from src.langgraphagenticai.state.state import State


class ChatbotWithToolNode:
    """
    Chatbot logic enhanced with tool integration.
    Used by both "Chatbot with Web" (Tavily) and "Chat with Docs" (retriever).
    """

    def __init__(self, model, system_prompt=None, max_history_tokens=None):
        # system_prompt: a string, or a function returning one (e.g. to include today's date)
        self.llm = model
        self.system_prompt = system_prompt
        self.max_history_tokens = max_history_tokens

    def create_chatbot(self, tools):
        """
        Returns a chatbot node function with the tools bound to the LLM.
        """
        llm_with_tools = self.llm.bind_tools(tools)

        def chatbot_node(state: State, config: RunnableConfig):
            """System prompt + custom instructions + recent history, then one model call."""
            messages = build_model_input(state["messages"], self.system_prompt, config, self.max_history_tokens)
            return {"messages": [llm_with_tools.invoke(messages)]}

        return chatbot_node
