import pytest
from langchain_core.messages import AIMessage, HumanMessage
from langgraph.types import Command

from src.langgraphagenticai.graph.graph_builder import GraphBuilder
from src.langgraphagenticai.nodes.ai_news_node import NO_NEWS_SUMMARY
from tests.conftest import pending_interrupt


class FakeTavily:
    def __init__(self, results):
        self.results = results
        self.calls = []

    def search(self, **kwargs):
        self.calls.append(kwargs)
        return {"results": self.results}


ARTICLES = [{"content": "New model released", "url": "https://example.com/a", "published_date": "2026-12-04"}]


def build(model, tavily, tmp_path, review_news=True):
    return GraphBuilder(
        model, tavily_client=tavily, review_news=review_news, news_output_dir=tmp_path
    ).setup_graph("AI News")


def news_input(frequency):
    return {"messages": [HumanMessage(frequency)], "frequency": frequency}


def test_review_then_save_writes_edited_summary(make_model, config, tmp_path):
    tavily = FakeTavily(ARTICLES)
    graph = build(make_model(AIMessage("### 2026-12-04\n- draft")), tavily, tmp_path)

    graph.invoke(news_input("weekly"), config)
    payload = pending_interrupt(graph, config)
    assert payload == {"type": "news_review", "frequency": "weekly", "summary": "### 2026-12-04\n- draft"}
    assert tavily.calls[0]["time_range"] == "w" and tavily.calls[0]["days"] == 7
    assert not (tmp_path / "weekly_summary.md").exists()  # nothing saved before review

    result = graph.invoke(Command(resume={"action": "save", "summary": "edited ✓ summary"}), config)
    saved = (tmp_path / "weekly_summary.md").read_text(encoding="utf-8")
    assert saved == "# Weekly AI News Summary\n\nedited ✓ summary\n"
    assert result["status"] == "saved"


def test_discard_writes_nothing(make_model, config, tmp_path):
    graph = build(make_model(AIMessage("draft")), FakeTavily(ARTICLES), tmp_path)
    graph.invoke(news_input("daily"), config)
    result = graph.invoke(Command(resume={"action": "discard"}), config)
    assert result["status"] == "discarded"
    assert list(tmp_path.iterdir()) == []


def test_without_review_saves_directly_and_creates_folder(make_model, config, tmp_path):
    out_dir = tmp_path / "AINews"
    graph = build(make_model(AIMessage("summary")), FakeTavily(ARTICLES), out_dir, review_news=False)
    result = graph.invoke(news_input("monthly"), config)
    assert result["status"] == "saved"
    assert (out_dir / "monthly_summary.md").exists()


def test_empty_results_skip_the_llm(make_model, config, tmp_path):
    graph = build(make_model(), FakeTavily([]), tmp_path)  # model would raise if called
    graph.invoke(news_input("daily"), config)
    assert pending_interrupt(graph, config)["summary"] == NO_NEWS_SUMMARY


def test_unknown_frequency_raises(make_model, config, tmp_path):
    graph = build(make_model(), FakeTavily(ARTICLES), tmp_path)
    with pytest.raises(ValueError, match="Unknown news frequency"):
        graph.invoke(news_input("hourly"), config)


def test_each_run_uses_its_own_frequency(make_model, tmp_path):
    """Regression: the old code read messages[0], so a second fetch reused the first frequency."""
    tavily = FakeTavily(ARTICLES)
    graph = build(make_model(AIMessage("a"), AIMessage("b")), tavily, tmp_path, review_news=False)
    graph.invoke(news_input("daily"), {"configurable": {"thread_id": "t1"}})
    graph.invoke(news_input("weekly"), {"configurable": {"thread_id": "t2"}})
    assert [c["time_range"] for c in tavily.calls] == ["d", "w"]


def test_extract_article_image_reads_og_and_twitter_tags():
    from src.langgraphagenticai.nodes.ai_news_node import extract_article_image

    html = '<head><meta content="/img/a.jpg?w=1&amp;h=2" property="og:image"></head>'
    assert extract_article_image(html, "https://news.example.com/story") == "https://news.example.com/img/a.jpg?w=1&h=2"
    assert extract_article_image('<meta name="twitter:image" content="https://cdn.example.com/b.png">', "https://x.com") == "https://cdn.example.com/b.png"
    assert extract_article_image("<head><title>No picture</title></head>", "https://x.com") == ""
    assert extract_article_image('<meta property="og:image" content="javascript:alert(1)">', "https://x.com") == ""


def test_article_pictures_are_passed_to_the_summary(monkeypatch, make_model, config, tmp_path):
    monkeypatch.setattr(
        "src.langgraphagenticai.nodes.ai_news_node.find_article_image", lambda url: "https://cdn.example.com/pic.jpg"
    )
    model = make_model(AIMessage("summary"))
    graph = build(model, FakeTavily(ARTICLES), tmp_path, review_news=False)
    graph.invoke(news_input("daily"), config)
    state = graph.get_state(config).values
    assert state["news_data"][0]["image"] == "https://cdn.example.com/pic.jpg"
