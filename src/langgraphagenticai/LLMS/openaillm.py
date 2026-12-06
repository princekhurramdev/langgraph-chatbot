import os

from langchain_openai import ChatOpenAI, OpenAIEmbeddings


class OpenaiLLM:
    """Creates OpenAI chat and embedding models from the sidebar controls.

    A key typed in the sidebar wins; otherwise OPENAI_API_KEY from the
    environment (or .env) is used.
    """

    def __init__(self, user_controls_input):
        self.user_controls_input = user_controls_input

    def _api_key(self):
        api_key = self.user_controls_input.get("OPENAI_API_KEY") or os.getenv("OPENAI_API_KEY")
        if not api_key:
            raise ValueError("OpenAI API key is missing.")
        return api_key

    def get_llm_model(self):
        return ChatOpenAI(
            api_key=self._api_key(),
            model=self.user_controls_input["selected_openai_model"],
            streaming=True,
        )

    def get_embeddings(self, model="text-embedding-3-small"):
        return OpenAIEmbeddings(api_key=self._api_key(), model=model)
