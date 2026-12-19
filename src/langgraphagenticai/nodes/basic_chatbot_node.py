from langchain_core.runnables import RunnableConfig

from src.langgraphagenticai.nodes.model_input import build_model_input, chat_system_prompt
from src.langgraphagenticai.state.state import State


class BasicChatbotNode:
    """Plain chat: system prompt + custom instructions + the recent part of the conversation."""

    def __init__(self, model, system_prompt=chat_system_prompt, max_history_tokens=None):
        self.llm = model
        self.system_prompt = system_prompt
        self.max_history_tokens = max_history_tokens

    def process(self, state: State, config: RunnableConfig) -> dict:
        """Generate the next reply."""
        messages = build_model_input(state["messages"], self.system_prompt, config, self.max_history_tokens)
        return {"messages": [self.llm.invoke(messages)]}
