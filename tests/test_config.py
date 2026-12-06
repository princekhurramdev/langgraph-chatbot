import pytest

from src.langgraphagenticai.config.app_config import Config
from src.langgraphagenticai.graph.graph_builder import GraphBuilder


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



def test_title_model_and_prices(tmp_path):
    ini = tmp_path / "app.ini"
    ini.write_text(
        "[DEFAULT]" + chr(10) + "OPENAI_MODEL_OPTIONS = big, small" + chr(10) + "MODEL_PRICES = big: 1.25/10, small: 0.05/0.4" + chr(10),
        encoding="utf-8",
    )
    config = Config(ini)
    assert config.get_title_model() == "small"
    assert config.get_model_prices() == {"big": (1.25, 10.0), "small": (0.05, 0.4)}

    ini.write_text(
        "[DEFAULT]" + chr(10) + "OPENAI_MODEL_OPTIONS = big" + chr(10) + "TITLE_MODEL = tiny" + chr(10) + "MODEL_PRICES = big: cheap" + chr(10),
        encoding="utf-8",
    )
    config = Config(ini)
    assert config.get_title_model() == "tiny"
    with pytest.raises(ValueError, match="MODEL_PRICES"):
        config.get_model_prices()
