from datetime import date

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


ARTICLES = [{"content": "New AI model released", "url": "https://example.com/a-new-model-released", "published_date": "2026-12-04"}]


def build(model, tavily, tmp_path, review_news=True):
    return GraphBuilder(
        model, tavily_client=tavily, review_news=review_news, news_output_dir=tmp_path
    ).setup_graph("AI News")


def news_input(frequency, topic=""):
    return {"messages": [HumanMessage(frequency)], "frequency": frequency, "topic": topic}


def saved_file(news_dir, frequency):
    """Where today's summary for a frequency is saved."""
    return news_dir / frequency / f"{date.today().isoformat()}.md"


def test_review_then_save_writes_edited_summary(make_model, config, tmp_path):
    tavily = FakeTavily(ARTICLES)
    graph = build(make_model(AIMessage("### 2026-12-04\n- draft")), tavily, tmp_path)

    graph.invoke(news_input("weekly"), config)
    payload = pending_interrupt(graph, config)
    assert payload == {"type": "news_review", "frequency": "weekly", "summary": "### 2026-12-04\n- draft"}
    assert tavily.calls[0]["time_range"] == "w" and tavily.calls[0]["days"] == 7
    assert not saved_file(tmp_path, "weekly").exists()  # nothing saved before review

    result = graph.invoke(Command(resume={"action": "save", "summary": "edited ✓ summary"}), config)
    saved = saved_file(tmp_path, "weekly").read_text(encoding="utf-8")
    assert saved == "# Weekly AI News Summary\n\nedited ✓ summary\n"
    assert result["status"] == "saved" and result["entry"] == date.today().isoformat()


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
    assert saved_file(out_dir, "monthly").exists()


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
    assert [c["time_range"] for c in tavily.calls] == ["d", "w", "w", "w", "w"]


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


def test_custom_topic_is_searched_and_noted_in_the_file(make_model, config, tmp_path):
    tavily = FakeTavily(ARTICLES)
    graph = build(make_model(AIMessage("summary")), tavily, tmp_path, review_news=False)
    graph.invoke(news_input("daily", topic="  AI in   healthcare "), config)
    assert tavily.calls[0]["query"] == "AI in healthcare"
    assert "_Topic: AI in healthcare_" in saved_file(tmp_path, "daily").read_text(encoding="utf-8")


def test_blank_topic_uses_the_default(make_model, config, tmp_path):
    from src.langgraphagenticai.nodes.ai_news_node import DEFAULT_NEWS_TOPIC

    tavily = FakeTavily(ARTICLES)
    graph = build(make_model(AIMessage("summary")), tavily, tmp_path, review_news=False)
    graph.invoke(news_input("daily"), config)
    assert tavily.calls[0]["query"] == DEFAULT_NEWS_TOPIC
    assert "_Topic:" not in saved_file(tmp_path, "daily").read_text(encoding="utf-8")


def test_archive_lists_entries_and_migrates_legacy_files(tmp_path):

    from src.langgraphagenticai.news_archive import entry_path, list_entries, migrate_legacy_files

    for entry in ("2026-12-01", "2026-12-03"):
        path = entry_path(tmp_path, "daily", entry)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("x", encoding="utf-8")
    legacy = tmp_path / "weekly_summary.md"
    legacy.write_text("old weekly", encoding="utf-8")

    assert list_entries(tmp_path, "daily") == ["2026-12-03", "2026-12-01"]
    moved = migrate_legacy_files(tmp_path, ("daily", "weekly"))
    assert not legacy.exists() and len(moved) == 1
    assert list_entries(tmp_path, "weekly") == [moved[0].stem]
    assert moved[0].read_text(encoding="utf-8") == "old weekly"
    with pytest.raises(ValueError):
        entry_path(tmp_path, "daily", "../secret")


def articles(count):
    return [
        {"title": f"Story number {n}", "content": f"Something happened in AI {n}.", "url": f"https://news.example.com/a-new-ai-story-{n}", "published_date": "Fri, 04 Dec 2026 10:00:00 GMT"}
        for n in range(count)
    ]


def stories(items, day="2026-12-04"):
    return f"### {day}\n\n" + "\n\n".join(f"#### {i['title']}\n\n[Read more]({i['url']})" for i in items)


def summarize(model, found, tmp_path, config, **kwargs):
    graph = build(model, FakeTavily(found), tmp_path, **kwargs)
    graph.invoke(news_input("weekly"), config)
    return pending_interrupt(graph, config)["summary"]


def test_a_short_digest_is_topped_up_to_eight_stories(make_model, config, tmp_path):
    found = articles(12)
    model = make_model(AIMessage(stories(found[:3])), AIMessage(stories(found[3:8])))
    summary = summarize(model, found, tmp_path, config)
    assert summary.count("#### ") == 8
    assert summary.count("### 2026-12-04\n") == 1  # one heading per date


def test_stories_the_model_still_skips_are_written_from_the_search_result(make_model, config, tmp_path):
    found = articles(10)
    model = make_model(AIMessage(stories(found[:2])), AIMessage("Sorry."))
    summary = summarize(model, found, tmp_path, config)
    assert summary.count("#### ") == 8
    assert "Something happened in AI 5" in summary and "Sorry" not in summary


def test_list_pages_are_dropped_and_a_thin_day_is_widened(make_model, config, tmp_path):
    listing = {"url": "https://techcrunch.com/category/artificial-intelligence/", "content": "headlines"}

    class ThinDay(FakeTavily):
        def search(self, **kwargs):
            self.calls.append(kwargs)
            return {"results": [*articles(1), listing] if kwargs["time_range"] == "d" else articles(14)}

    tavily = ThinDay([])
    graph = build(make_model(AIMessage(stories(articles(8)))), tavily, tmp_path)
    graph.invoke(news_input("daily"), config)
    assert [c["time_range"] for c in tavily.calls] == ["d", "w"]
    urls = [item["url"] for item in graph.get_state(config).values["news_data"]]
    assert len(urls) == 14 and listing["url"] not in urls
