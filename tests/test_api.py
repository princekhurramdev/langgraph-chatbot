import json
from datetime import date

import pytest
from fastapi.testclient import TestClient
from langchain_core.embeddings import DeterministicFakeEmbedding
from langchain_core.messages import AIMessage
from langchain_core.tools import tool

from src.langgraphagenticai.api.server import create_app
from src.langgraphagenticai.api.services import AppServices
from src.langgraphagenticai.api.store import ChatStore
from tests.conftest import FakeChatModel, tool_call_message
from tests.test_ai_news import ARTICLES, FakeTavily

TODAY = date.today().isoformat()


def news_threads(client):
    store = client.app.state.services.store
    rows = store._conn.execute("SELECT DISTINCT thread_id FROM checkpoints WHERE thread_id LIKE 'news-%'").fetchall()
    return [row[0] for row in rows]


def parse_sse(text):
    events = []
    for block in text.strip().split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.splitlines() if ": " in line)
        events.append((lines["event"], json.loads(lines["data"])))
    return events


@pytest.fixture
def make_client(tmp_path):
    def _make(*responses, auto_title=False, db_name="app.db", searches=None, titles=(), signed_in=True):
        model = FakeChatModel(messages=iter(responses))
        title_model = FakeChatModel(messages=iter(titles))
        searches = searches if searches is not None else []

        @tool("tavily_search")
        def fake_search(query: str) -> str:
            """Fake web search."""
            searches.append(query)
            return json.dumps({"query": query, "results": [{"title": "Docs", "url": "https://example.com", "content": "LangGraph 1.2"}]})

        services = AppServices(
            store=ChatStore(tmp_path / db_name),
            models=["fake-model"],
            llm_factory=lambda name: title_model if name == "title-model" else model,
            title_model="title-model",
            embeddings_factory=lambda: DeterministicFakeEmbedding(size=32),
            index_dir=tmp_path / "indexes",
            news_dir=tmp_path / "news",
            openai_key=lambda: "test-key",
            tavily_key=lambda: "test-key",
            web_tools=[fake_search],
            tavily_client=FakeTavily(ARTICLES),
            auto_title=auto_title,
        )
        client = TestClient(create_app(services))
        if signed_in:
            sign_in(client)
        return client

    return _make


def sign_in(client, username="tester", password="correct horse"):
    """Create the account on first use, otherwise log in to it."""
    if client.get("/api/auth/status").json()["has_users"]:
        response = client.post("/api/auth/login", json={"login": username, "password": password})
        if response.status_code == 200:
            return response.json()
    response = client.post("/api/auth/register", json={"username": username, "password": password})
    assert response.status_code == 201, response.text
    return response.json()


def new_chat(client, mode="chat"):
    response = client.post("/api/chats", json={"mode": mode})
    assert response.status_code == 201
    return response.json()


def test_config_never_exposes_keys(make_client):
    body = make_client().get("/api/config").json()
    assert body["keys"] == {"openai": True, "tavily": True}
    assert "test-key" not in json.dumps(body)
    assert [m["id"] for m in body["modes"]] == ["chat", "web", "docs"]


def test_chat_crud_and_validation(make_client):
    client = make_client()
    chat = new_chat(client)
    assert chat["title"] == "New chat" and chat["model"] == "fake-model"
    assert client.post("/api/chats", json={"mode": "nope"}).status_code == 400

    renamed = client.patch(f"/api/chats/{chat['id']}", json={"title": "Renamed"}).json()
    assert renamed["title"] == "Renamed"
    assert [c["id"] for c in client.get("/api/chats").json()] == [chat["id"]]

    assert client.delete(f"/api/chats/{chat['id']}").status_code == 204
    assert client.get("/api/chats").json() == []
    assert client.get(f"/api/chats/{chat['id']}/messages").status_code == 404


def test_message_streams_tokens_and_sets_title(make_client):
    client = make_client(AIMessage("Hello there!"), auto_title=True, titles=[AIMessage("Greeting Chat")])
    chat = new_chat(client)

    response = client.post(f"/api/chats/{chat['id']}/messages", json={"content": "hi"})
    events = parse_sse(response.text)
    assert "".join(d["text"] for e, d in events if e == "token") == "Hello there!"
    assert ("title", {"title": "Greeting Chat"}) in events
    assert events[-1][0] == "done"

    history = client.get(f"/api/chats/{chat['id']}/messages").json()
    assert history["chat"]["title"] == "Greeting Chat"
    assert history["items"] == [{"role": "user", "content": "hi"}, {"role": "assistant", "content": "Hello there!"}]


def test_web_search_approval_flow(make_client):
    searches = []
    client = make_client(
        tool_call_message("tavily_search", {"query": "langgraph"}),
        AIMessage("It is 1.2."),
        searches=searches,
    )
    chat = new_chat(client, "web")

    events = parse_sse(client.post(f"/api/chats/{chat['id']}/messages", json={"content": "version?"}).text)
    assert ("tool_call", {"role": "tool_call", "name": "tavily_search", "args": {"query": "langgraph"}}) in events
    interrupt = next(d for e, d in events if e == "interrupt")
    assert interrupt["type"] == "tool_approval" and searches == []

    # history shows the pending approval; new messages are blocked until answered
    assert client.get(f"/api/chats/{chat['id']}/messages").json()["pending"]["type"] == "tool_approval"
    assert client.post(f"/api/chats/{chat['id']}/messages", json={"content": "again"}).status_code == 409

    events = parse_sse(client.post(f"/api/chats/{chat['id']}/resume", json={"approved": True}).text)
    tool_result = next(d for e, d in events if e == "tool_result")
    assert tool_result["kind"] == "web" and tool_result["sources"][0]["url"] == "https://example.com"
    assert "".join(d["text"] for e, d in events if e == "token") == "It is 1.2."
    assert searches == ["langgraph"]
    assert client.get(f"/api/chats/{chat['id']}/messages").json()["pending"] is None


def test_web_search_deny_flow(make_client):
    searches = []
    client = make_client(
        tool_call_message("tavily_search", {"query": "x"}), AIMessage("No search done."), searches=searches
    )
    chat = new_chat(client, "web")
    client.post(f"/api/chats/{chat['id']}/messages", json={"content": "q"})
    events = parse_sse(client.post(f"/api/chats/{chat['id']}/resume", json={"approved": False}).text)
    assert searches == []
    assert "".join(d["text"] for e, d in events if e == "token") == "No search done."
    items = client.get(f"/api/chats/{chat['id']}/messages").json()["items"]
    assert {"role": "event", "content": "Web search declined"} in items


def test_docs_upload_and_cited_answer(make_client):
    client = make_client(
        tool_call_message("search_documents", {"query": "deadline"}),
        AIMessage("The deadline is 15 January [notes.txt]."),
    )
    chat = new_chat(client, "docs")

    # asking before uploading is rejected
    assert client.post(f"/api/chats/{chat['id']}/messages", json={"content": "q"}).status_code == 400
    assert client.post(
        f"/api/chats/{chat['id']}/documents", files={"files": ("bad.png", b"x", "image/png")}
    ).status_code == 400

    upload = client.post(
        f"/api/chats/{chat['id']}/documents",
        files={"files": ("notes.txt", b"The project deadline is 15 January.", "text/plain")},
    ).json()
    assert upload == {"documents": ["notes.txt"], "chunks": 1}

    events = parse_sse(client.post(f"/api/chats/{chat['id']}/messages", json={"content": "When?"}).text)
    tool_result = next(d for e, d in events if e == "tool_result")
    assert tool_result["kind"] == "docs" and tool_result["passages"][0]["citation"] == "[notes.txt]"
    assert client.get(f"/api/chats/{chat['id']}/messages").json()["documents"] == ["notes.txt"]


def test_news_review_save_and_discard(make_client):
    client = make_client(AIMessage("### 2026-12-04\n- draft"), AIMessage("other draft"))

    events = parse_sse(client.post("/api/news/runs", json={"frequency": "daily"}).text)
    run_id = events[0][1]["run_id"]
    interrupt = next(d for e, d in events if e == "interrupt")
    assert interrupt["summary"] == "### 2026-12-04\n- draft"
    assert client.get("/api/news/daily").json()["markdown"] is None

    saved = client.post(f"/api/news/runs/{run_id}/resume", json={"action": "save", "summary": "edited"}).json()
    assert saved == {"status": "saved", "frequency": "daily", "entry": TODAY}
    news = client.get("/api/news/daily").json()
    assert news["markdown"] == "# Daily AI News Summary\n\nedited\n"
    assert news["entry"] == TODAY and news["entries"] == [TODAY]
    assert news_threads(client) == []  # the finished run's saved state was deleted

    events = parse_sse(client.post("/api/news/runs", json={"frequency": "weekly"}).text)
    run_id = events[0][1]["run_id"]
    discarded = client.post(f"/api/news/runs/{run_id}/resume", json={"action": "discard"}).json()
    assert discarded["status"] == "discarded"
    assert client.get("/api/news/weekly").json()["markdown"] is None
    assert client.post("/api/news/runs", json={"frequency": "hourly"}).status_code == 400


def test_history_survives_restart(make_client):
    client = make_client(AIMessage("first answer"))
    chat = new_chat(client)
    client.post(f"/api/chats/{chat['id']}/messages", json={"content": "remember me"})

    restarted = make_client()  # new app + new store on the same SQLite file
    history = restarted.get(f"/api/chats/{chat['id']}/messages").json()
    assert history["items"][0] == {"role": "user", "content": "remember me"}
    assert history["items"][1] == {"role": "assistant", "content": "first answer"}


def test_missing_keys_return_clear_error(make_client):
    client = make_client()
    client.app.state.services.openai_key = lambda: ""
    chat = new_chat(client)
    response = client.post(f"/api/chats/{chat['id']}/messages", json={"content": "hi"})
    assert response.status_code == 400 and "OPENAI_API_KEY" in response.json()["detail"]


def test_custom_instructions_are_saved_and_sent_to_the_model(make_client, monkeypatch):
    client = make_client(AIMessage("ok"))
    chat = new_chat(client)
    updated = client.patch(f"/api/chats/{chat['id']}", json={"instructions": "Always answer in Urdu."}).json()
    assert updated["instructions"] == "Always answer in Urdu."
    assert client.patch(f"/api/chats/{chat['id']}", json={"instructions": "x" * 4001}).status_code == 422

    seen = []
    original = FakeChatModel._stream

    def recording_stream(self, messages, *args, **kwargs):
        seen.append(messages)
        yield from original(self, messages, *args, **kwargs)

    monkeypatch.setattr(FakeChatModel, "_stream", recording_stream)
    client.post(f"/api/chats/{chat['id']}/messages", json={"content": "hi"})
    system = seen[0][0]
    assert system.type == "system" and "Always answer in Urdu." in system.content


def test_a_running_chat_rejects_a_second_message(make_client):
    client = make_client(AIMessage("first"), AIMessage("second"))
    chat = new_chat(client)
    locks = client.app.state.chat_locks
    token = locks.acquire(chat["id"])  # pretend another tab is mid-answer
    response = client.post(f"/api/chats/{chat['id']}/messages", json={"content": "hi"})
    assert response.status_code == 409 and "still answering" in response.json()["detail"]
    assert client.delete(f"/api/chats/{chat['id']}").status_code == 409

    locks.release(chat["id"], token)
    events = parse_sse(client.post(f"/api/chats/{chat['id']}/messages", json={"content": "hi"}).text)
    assert "".join(d["text"] for e, d in events if e == "token") == "first"
    assert not locks.is_running(chat["id"])  # released when the stream ended


def test_news_topic_history_and_cleanup_without_review(make_client):
    client = make_client(AIMessage("### 2026-12-04\n- story"))
    tavily = client.app.state.services.tavily_client
    events = parse_sse(client.post("/api/news/runs", json={"frequency": "weekly", "review": False, "topic": "AI chips"}).text)
    assert ("saved", {"frequency": "weekly", "entry": TODAY}) in events
    assert tavily.calls[-1]["query"] == "AI chips"
    assert news_threads(client) == []

    news = client.get("/api/news/weekly").json()
    assert news["entries"] == [TODAY] and "_Topic: AI chips_" in news["markdown"]
    assert client.get(f"/api/news/weekly?entry={TODAY}").json()["markdown"] == news["markdown"]
    assert client.get("/api/news/weekly?entry=2020-01-01").json()["markdown"] is None
    assert client.get("/api/news/weekly?entry=../../etc").status_code == 400
    assert "news_default_topic" in client.get("/api/config").json()


def test_leftover_news_runs_are_removed_at_startup(make_client):
    client = make_client(AIMessage("draft"))
    client.post("/api/news/runs", json={"frequency": "daily"})  # paused for review, never answered
    assert len(news_threads(client)) == 1
    restarted = make_client()
    assert news_threads(restarted) == []


def test_remove_one_document(make_client):
    client = make_client()
    chat = new_chat(client, "docs")
    url = f"/api/chats/{chat['id']}/documents"
    client.post(url, files=[("files", ("a.txt", b"Alpha facts.", "text/plain")), ("files", ("b.txt", b"Beta facts.", "text/plain"))])

    assert client.delete(f"{url}/a.txt").json() == {"documents": ["b.txt"]}
    services = client.app.state.services
    store, _ = services.get_index(chat["id"])
    assert {doc.metadata["source"] for doc in store.documents.values()} == {"b.txt"}
    assert client.delete(f"{url}/missing.txt").status_code == 404

    assert client.delete(f"{url}/b.txt").json() == {"documents": []}
    assert services.get_index(chat["id"]) == (None, None)
    assert client.get(f"/api/chats/{chat['id']}/messages").json()["documents"] == []


def test_caches_are_bounded(make_client):
    client = make_client()
    services = client.app.state.services
    services.max_cached_graphs = 2
    for ask, review in ((True, True), (False, True), (True, False)):
        services.graph("Basic Chatbot", "fake-model", ask_before_search=ask, review_news=review)
    assert len(services._graphs) == 2


def test_uploading_a_file_again_replaces_its_old_passages(make_client):
    client = make_client()
    chat = new_chat(client, "docs")
    url = f"/api/chats/{chat['id']}/documents"
    client.post(url, files=[("files", ("a.txt", b"Old alpha facts.", "text/plain")), ("files", ("b.txt", b"Beta facts.", "text/plain"))])
    response = client.post(url, files=[("files", ("a.txt", b"New alpha facts.", "text/plain"))])

    assert response.json()["documents"] == ["a.txt", "b.txt"]
    store, _ = client.app.state.services.get_index(chat["id"])
    texts = sorted(doc.page_content for doc in store.documents.values())
    assert texts == ["Beta facts.", "New alpha facts."]


def test_a_new_upload_that_replaces_every_file_still_works(make_client):
    client = make_client()
    chat = new_chat(client, "docs")
    url = f"/api/chats/{chat['id']}/documents"
    client.post(url, files=[("files", ("a.txt", b"Old alpha facts.", "text/plain"))])
    client.post(url, files=[("files", ("a.txt", b"New alpha facts.", "text/plain"))])

    store, _ = client.app.state.services.get_index(chat["id"])
    assert [doc.page_content for doc in store.documents.values()] == ["New alpha facts."]


def test_requests_for_other_host_names_are_refused(make_client):
    """A page that points its own domain at 127.0.0.1 (DNS rebinding) must not reach the app."""
    client = make_client()
    assert client.get("/api/chats", headers={"Host": "attacker.example"}).status_code == 400
    assert client.get("/api/chats", headers={"Host": "localhost:8000"}).status_code == 200
    assert client.get("/api/chats", headers={"Host": "127.0.0.1:8000"}).status_code == 200


def test_a_stopped_reply_keeps_the_text_written_so_far(tmp_path):
    from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
    from langchain_core.messages import HumanMessage

    from src.langgraphagenticai.api.streaming import run_events
    from src.langgraphagenticai.graph.graph_builder import GraphBuilder

    model = GenericFakeChatModel(messages=iter([AIMessage("one two three four")]))  # streams word by word
    graph = GraphBuilder(model).setup_graph("Basic Chatbot")
    config = {"configurable": {"thread_id": "t1"}}
    events = run_events(graph, {"messages": [HumanMessage("count")]}, config, save_partial=True)
    assert next(events) == ("token", {"text": "one"})
    next(events)
    events.close()  # what happens when the user clicks Stop

    messages = graph.get_state(config).values["messages"]
    assert [type(m).__name__ for m in messages] == ["HumanMessage", "AIMessage"]
    assert messages[-1].content.startswith("one") and messages[-1].content != "one two three four"


def test_a_rename_during_the_first_reply_is_not_overwritten_by_the_ai_title(make_client):
    client = make_client(AIMessage("Hello there!"), auto_title=True, titles=[AIMessage("Greeting Chat")])
    chat = new_chat(client)
    client.app.state.services.store.update(chat["id"], title="My own name")  # simulates a rename racing the title
    services = client.app.state.services
    # The provisional title check is what protects a rename; call the flow end to end.
    client.post(f"/api/chats/{chat['id']}/messages", json={"content": "hi"})
    assert services.store.get(chat["id"])["title"] == "My own name"


def test_usage_is_counted_per_chat_with_optional_prices():
    from src.langgraphagenticai.api.streaming import chat_usage

    def reply(model_name, tokens_in, tokens_out):
        return AIMessage(
            "x",
            usage_metadata={"input_tokens": tokens_in, "output_tokens": tokens_out, "total_tokens": tokens_in + tokens_out},
            response_metadata={"model_name": model_name},
        )

    messages = [reply("gpt-nano-2026-01-01", 1_000_000, 0), reply("gpt-nano", 0, 500_000)]
    assert chat_usage(messages) == {"input_tokens": 1_000_000, "output_tokens": 500_000, "total_tokens": 1_500_000, "cost": None}
    assert chat_usage(messages, {"gpt-nano": (0.10, 0.40)})["cost"] == 0.3
    assert chat_usage(messages + [reply("other", 1, 1)], {"gpt-nano": (0.10, 0.40)})["cost"] is None  # unknown price


def test_messages_end_with_a_usage_event(make_client):
    client = make_client(AIMessage("Hello there!"))
    chat = new_chat(client)
    events = parse_sse(client.post(f"/api/chats/{chat['id']}/messages", json={"content": "hi"}).text)
    assert [e for e, _ in events][-2:] == ["usage", "done"]
    assert client.get(f"/api/chats/{chat['id']}/messages").json()["usage"]["total_tokens"] >= 0


def test_upload_limits(make_client, monkeypatch):
    import src.langgraphagenticai.api.server as server

    client = make_client()
    chat = new_chat(client, "docs")
    url = f"/api/chats/{chat['id']}/documents"
    monkeypatch.setattr(server, "MAX_UPLOAD_MB", 1)
    response = client.post(url, files=[("files", ("big.txt", b"x" * (1024 * 1024 + 1), "text/plain"))])
    assert response.status_code == 413 and "big.txt" in response.json()["detail"]

    monkeypatch.setattr(server, "MAX_UPLOAD_FILES", 2)
    files = [("files", (f"{n}.txt", b"text", "text/plain")) for n in range(3)]
    assert client.post(url, files=files).status_code == 400
    assert client.get(f"/api/chats/{chat['id']}/messages").json()["documents"] == []


def test_a_news_review_cannot_be_saved_twice_at_once(make_client):
    client = make_client(AIMessage("Draft summary"))
    events = parse_sse(client.post("/api/news/runs", json={"frequency": "daily"}).text)
    run_id = next(data["run_id"] for event, data in events if event == "run")
    token = client.app.state.chat_locks.acquire(run_id)  # a first Save still in progress
    assert client.post(f"/api/news/runs/{run_id}/resume", json={"action": "save"}).status_code == 409
    client.app.state.chat_locks.release(run_id, token)
    assert client.post(f"/api/news/runs/{run_id}/resume", json={"action": "save"}).json()["status"] == "saved"
