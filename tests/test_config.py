import pytest

from src.langgraphagenticai.graph.graph_builder import GraphBuilder
from src.langgraphagenticai.ui.uiconfigfile import Config


def test_config_options():
    config = Config()
    assert config.get_llm_options() == ["Openai"]
    assert config.get_usecase_options() == ["Basic Chatbot", "Chatbot with Web", "AI News", "Chat with Docs"]
    assert all(config.get_openai_model_options())


def test_unknown_usecase_raises(make_model):
    with pytest.raises(ValueError, match="Unknown use case"):
        GraphBuilder(make_model()).setup_graph("Nope")


def test_tavily_key_required_for_web_and_news(make_model):
    for usecase in ("Chatbot with Web", "AI News"):
        with pytest.raises(ValueError, match="Tavily API key"):
            GraphBuilder(make_model()).setup_graph(usecase)
