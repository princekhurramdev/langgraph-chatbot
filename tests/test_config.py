import pytest

from src.langgraphagenticai.graph.graph_builder import GraphBuilder
from src.langgraphagenticai.config.app_config import Config


def test_config_options():
    config = Config()
    assert config.get_openai_model_options() and all(config.get_openai_model_options())
    assert config.get_embedding_model()
    assert config.get_max_history_tokens() > 0


def test_unknown_usecase_raises(make_model):
    with pytest.raises(ValueError, match="Unknown use case"):
        GraphBuilder(make_model()).setup_graph("Nope")


def test_tavily_key_required_for_web_and_news(make_model):
    for usecase in ("Chatbot with Web", "AI News"):
        with pytest.raises(ValueError, match="Tavily API key"):
            GraphBuilder(make_model()).setup_graph(usecase)
