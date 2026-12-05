"""Count the OpenAI tokens each request uses, so you can see what the app costs."""

import threading
from typing import Any

from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, LLMResult


class UsageCounter(BaseCallbackHandler):
    """
    A LangChain callback: pass it in a run's config (`{"callbacks": [counter]}`) and it adds
    up the input and output tokens of every model call in that run, including tool loops.
    """

    def __init__(self) -> None:
        super().__init__()
        self._lock = threading.Lock()
        self.input_tokens = 0
        self.output_tokens = 0
        self.calls = 0

    def on_llm_end(self, response: LLMResult, **kwargs: Any) -> None:
        for generations in response.generations:
            for generation in generations:
                message = generation.message if isinstance(generation, ChatGeneration) else None
                usage = getattr(message, "usage_metadata", None) if isinstance(message, AIMessage) else None
                if usage:
                    with self._lock:
                        self.input_tokens += usage.get("input_tokens", 0)
                        self.output_tokens += usage.get("output_tokens", 0)
                        self.calls += 1

    @property
    def total(self) -> int:
        return self.input_tokens + self.output_tokens
