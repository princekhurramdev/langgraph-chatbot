import pytest
from langchain_core.messages import AIMessage, HumanMessage

from src.langgraphagenticai.api import news_store
from src.langgraphagenticai.graph.graph_builder import GraphBuilder
from src.langgraphagenticai.nodes import ai_news_node
from src.langgraphagenticai.nodes.ai_news_node import NO_NEWS_SUMMARY, is_public_url

# The real lookup, kept before the autouse fixture in conftest replaces it.
real_find_article_image = ai_news_node.find_article_image


class FakeTavily:
    def __init__(self, results):
        self.results = results
        self.calls = []

    def search(self, **kwargs):
        self.calls.append(kwargs)
        return {"results": self.results}


ARTICLES = [{"content": "New model released", "url": "https://example.com/a", "published_date": "2026-12-04"}]


def build(model, tavily, tmp_path):
    return GraphBuilder(model, tavily_client=tavily, news_output_dir=tmp_path).setup_graph("AI News")


def news_input(frequency):
    return {"messages": [HumanMessage(frequency)], "frequency": frequency}


def test_summary_is_saved_and_folder_created(make_model, config, tmp_path):
    tavily = FakeTavily(ARTICLES)
    out_dir = tmp_path / "AINews"
    graph = build(make_model(AIMessage("### 2026-12-04\n- summary ✓")), tavily, out_dir)
    result = graph.invoke(news_input("weekly"), config)
    assert tavily.calls[0]["time_range"] == "w" and tavily.calls[0]["days"] == 7
    assert result["status"] == "saved"
    saved = (out_dir / "weekly_summary.md").read_text(encoding="utf-8")
    assert saved == "# Weekly AI News Summary\n\n### 2026-12-04\n- summary ✓\n"


def test_empty_results_skip_the_llm(make_model, config, tmp_path):
    graph = build(make_model(), FakeTavily([]), tmp_path)  # model would raise if called
    result = graph.invoke(news_input("daily"), config)
    assert result["summary"] == NO_NEWS_SUMMARY


def test_unknown_frequency_raises(make_model, config, tmp_path):
    graph = build(make_model(), FakeTavily(ARTICLES), tmp_path)
    with pytest.raises(ValueError, match="Unknown news frequency"):
        graph.invoke(news_input("hourly"), config)


def test_each_run_uses_its_own_frequency(make_model, tmp_path):
    """Regression: the old code read messages[0], so a second fetch reused the first frequency."""
    tavily = FakeTavily(ARTICLES)
    graph = build(make_model(AIMessage("a"), AIMessage("b")), tavily, tmp_path)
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
    graph = build(model, FakeTavily(ARTICLES), tmp_path)
    graph.invoke(news_input("daily"), config)
    state = graph.get_state(config).values
    assert state["news_data"][0]["image"] == "https://cdn.example.com/pic.jpg"


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1/admin",
        "http://localhost:8000/api/chats",
        "http://10.0.0.5/",
        "http://192.168.1.1/",
        "http://169.254.169.254/latest/meta-data/",  # cloud metadata service
        "http://[::1]/",
        "http://[::ffff:127.0.0.1]/",
        "http://0.0.0.0/",
        "ftp://example.com/file",
        "file:///etc/passwd",
        "not a url",
    ],
)
def test_private_and_non_http_urls_are_blocked(url):
    assert is_public_url(url) is False
    assert real_find_article_image(url) == ""


def test_public_address_is_allowed():
    assert is_public_url("https://8.8.8.8/news") is True


def test_redirect_to_private_address_is_blocked(monkeypatch):
    """A public page that redirects to localhost must not be followed."""
    import httpx

    def handler(request):
        if request.url.host == "8.8.8.8":
            return httpx.Response(302, headers={"location": "http://127.0.0.1/secret"})
        raise AssertionError("the private address was requested")

    transport = httpx.MockTransport(handler)
    real_client = httpx.Client
    monkeypatch.setattr(ai_news_node.httpx, "Client", lambda **kw: real_client(transport=transport, **kw))
    assert real_find_article_image("https://8.8.8.8/article") == ""


def test_each_run_keeps_a_dated_copy_and_old_copies_are_pruned(make_model, config, tmp_path, monkeypatch):
    monkeypatch.setattr(news_store, "HISTORY_KEEP", 2)
    graph = build(make_model(AIMessage("one"), AIMessage("two"), AIMessage("three")), FakeTavily(ARTICLES), tmp_path)
    folder = tmp_path / "history" / "daily"
    for i in range(3):
        graph.invoke(news_input("daily"), {"configurable": {"thread_id": f"run-{i}"}})
        # make the next copy's name unique without waiting a second
        for path in folder.glob("*.md"):
            if not path.stem.startswith("2000"):
                path.rename(folder / f"2000-01-0{i + 1}_000000.md")
    copies = sorted(p.name for p in folder.glob("*.md"))
    assert copies == ["2000-01-02_000000.md", "2000-01-03_000000.md"]
    assert (tmp_path / "daily_summary.md").read_text(encoding="utf-8").endswith("three\n")


def test_fetch_news_job_runs_the_workflow(make_model, tmp_path):
    from src.langgraphagenticai.api.services import AppServices
    from src.langgraphagenticai.api.store import ChatStore
    from src.langgraphagenticai.jobs import fetch_news

    model = make_model(AIMessage("scheduled summary"))
    services = AppServices(
        store=ChatStore(tmp_path / "app.db"), models=["fake-model"], llm_factory=lambda name: model,
        embeddings_factory=lambda: None, index_dir=tmp_path / "indexes", news_dir=tmp_path / "news",
        openai_key=lambda: "k", tavily_key=lambda: "k", tavily_client=FakeTavily(ARTICLES),
    )
    path = fetch_news.run("weekly", services=services)
    assert path.endswith("weekly_summary.md")
    assert "scheduled summary" in (tmp_path / "news" / "weekly_summary.md").read_text(encoding="utf-8")
    assert services.start_news_run("weekly")  # the job released its lock
