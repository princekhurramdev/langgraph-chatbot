from langchain_core.messages import SystemMessage

from src.langgraphagenticai.state.state import State


class ChatbotWithToolNode:
    """
    Chatbot logic enhanced with tool integration.
    Used by both "Chatbot with Web" (Tavily) and "Chat with Docs" (retriever).
    """

    def __init__(self, model, system_prompt=None):
        # system_prompt: a string, or a function returning one (e.g. to include today's date)
        self.llm = model
        self.system_prompt = system_prompt

    def create_chatbot(self, tools):
        """
        Returns a chatbot node function with the tools bound to the LLM.
        """
        llm_with_tools = self.llm.bind_tools(tools)

        def chatbot_node(state: State):
            """
            Chatbot logic for processing the input state and returning a response.
            """
            messages = state["messages"]
            prompt = self.system_prompt() if callable(self.system_prompt) else self.system_prompt
            if prompt:
                messages = [SystemMessage(content=prompt), *messages]
            return {"messages": [llm_with_tools.invoke(messages)]}

        return chatbot_node
