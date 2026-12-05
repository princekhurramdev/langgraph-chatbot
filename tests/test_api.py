import json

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


def parse_sse(text):
    events = []
    for block in text.strip().split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.splitlines() if ": " in line)
        events.append((lines["event"], json.loads(lines["data"])))
    return events


@pytest.fixture
def make_client(tmp_path):
    def _make(*responses, auto_title=False, db_name="app.db", searches=None):
        model = FakeChatModel(messages=iter(responses))
        searches = searches if searches is not None else []

        @tool("tavily_search")
        def fake_search(query: str) -> str:
            """Fake web search."""
            searches.append(query)
            return json.dumps({"query": query, "results": [{"title": "Docs", "url": "https://example.com", "content": "LangGraph 1.2"}]})

        services = AppServices(
            store=ChatStore(tmp_path / db_name),
            models=["fake-model"],
            llm_factory=lambda name: model,
            embeddings_factory=lambda: DeterministicFakeEmbedding(size=32),
            index_dir=tmp_path / "indexes",
            news_dir=tmp_path / "news",
            openai_key=lambda: "test-key",
            tavily_key=lambda: "test-key",
            web_tools=[fake_search],
            tavily_client=FakeTavily(ARTICLES),
            auto_title=auto_title,
        )
        return TestClient(create_app(services))

    return _make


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
    client = make_client(AIMessage("Hello there!"), AIMessage("Greeting Chat"), auto_title=True)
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


def test_news_run_saves_summary(make_client):
    client = make_client(AIMessage("### 2026-12-04\n- summary"))

    events = parse_sse(client.post("/api/news/runs", json={"frequency": "daily"}).text)
    assert events[0][0] == "run"
    assert ("saved", {"frequency": "daily", "location": "AINews/daily_summary.md"}) in events
    assert not any(e == "interrupt" for e, _ in events)
    assert client.get("/api/news/daily").json()["markdown"] == "# Daily AI News Summary\n\n### 2026-12-04\n- summary\n"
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


def test_news_history_endpoints(make_client):
    client = make_client(AIMessage("first"), AIMessage("second"))
    client.post("/api/news/runs", json={"frequency": "daily"})
    history = client.get("/api/news/daily/history").json()
    assert len(history) == 1
    entry = client.get(f"/api/news/daily/history/{history[0]['id']}").json()
    assert entry["markdown"] == "# Daily AI News Summary\n\nfirst\n"

    assert client.get("/api/news/daily/history/..%2F..%2Fapp").status_code == 404  # only dated ids
    assert client.get("/api/news/daily/history/2000-01-01_000000").status_code == 404
    assert client.get("/api/news/weekly/history").json() == []
    assert client.get("/api/news/hourly/history").status_code == 400


def test_remove_and_replace_documents(make_client):
    client = make_client()
    chat = new_chat(client, mode="docs")
    upload = lambda name, text: client.post(
        f"/api/chats/{chat['id']}/documents", files={"files": (name, text, "text/plain")}
    ).json()

    upload("a.txt", b"Alpha facts.")
    assert upload("b.txt", b"Beta facts.")["documents"] == ["a.txt", "b.txt"]
    assert upload("a.txt", b"New alpha facts.")["documents"] == ["b.txt", "a.txt"]  # replaced, not duplicated

    services = client.app.state.services
    store, _ = services.get_index(chat["id"])
    sources = sorted(doc.metadata["source"] for doc in store.docstore._dict.values())
    assert sources == ["a.txt", "b.txt"]  # the old a.txt chunk is gone

    assert client.delete(f"/api/chats/{chat['id']}/documents/a.txt").json() == {"documents": ["b.txt"]}
    store, _ = services.get_index(chat["id"])
    assert [doc.metadata["source"] for doc in store.docstore._dict.values()] == ["b.txt"]
    assert client.delete(f"/api/chats/{chat['id']}/documents/a.txt").status_code == 404

    assert client.delete(f"/api/chats/{chat['id']}/documents/b.txt").json() == {"documents": []}
    assert services.get_index(chat["id"]) == (None, None)  # nothing left: index removed


def test_token_usage_is_recorded(make_client):
    reply = AIMessage("hello", usage_metadata={"input_tokens": 12, "output_tokens": 5, "total_tokens": 17})
    news = AIMessage("news", usage_metadata={"input_tokens": 100, "output_tokens": 40, "total_tokens": 140})
    client = make_client(reply, news)
    chat = new_chat(client)
    client.post(f"/api/chats/{chat['id']}/messages", json={"content": "hi"})
    client.post("/api/news/runs", json={"frequency": "daily"})

    usage = client.get("/api/usage").json()
    assert usage["today"] == {"requests": 2, "input_tokens": 112, "output_tokens": 45}
    assert usage["all_time"] == usage["today"]
    assert {row["name"]: row["input_tokens"] for row in usage["by_kind"]} == {"news": 100, "chat": 12}
    assert usage["by_model"][0]["name"] == "fake-model"


def test_models_the_key_cannot_use_are_hidden(make_client):
    client = make_client()
    services = client.app.state.services
    services.models = ["model-a", "model-b", "model-c"]
    services.model_lister = lambda: ["model-b", "model-c", "other"]
    assert client.get("/api/config").json()["models"] == ["model-b", "model-c"]

    chat = new_chat(client)
    assert chat["model"] == "model-b"  # default is the first usable one
    # a configured but unusable model falls back to the default; an unknown one is an error
    assert client.post("/api/chats", json={"mode": "chat", "model": "model-a"}).json()["model"] == "model-b"
    assert client.post("/api/chats", json={"mode": "chat", "model": "nope"}).status_code == 400


def test_model_check_failure_keeps_the_configured_list(make_client):
    client = make_client()
    services = client.app.state.services

    def broken():
        raise ConnectionError("offline")

    services.model_lister = broken
    assert client.get("/api/config").json()["models"] == ["fake-model"]


def test_requests_get_a_request_id(make_client):
    client = make_client()
    response = client.get("/api/chats")
    assert len(response.headers["X-Request-ID"]) == 12
    assert client.get("/api/chats", headers={"X-Request-ID": "abc123"}).headers["X-Request-ID"] == "abc123"
