"""Daily limits. The first account is the owner (no limits); "member" is anyone who signs up later."""

import sqlite3
from dataclasses import replace
from io import BytesIO

import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage
from pypdf import PdfWriter

from src.langgraphagenticai.api.limits import Limits, UsageStore
from src.langgraphagenticai.api.server import create_app
from src.langgraphagenticai.config.app_config import Config
from src.langgraphagenticai.tools.search_tool import SEARCH_LIMIT_REACHED, get_tools, limit_tool
from tests import test_api
from tests.conftest import tool_call_message
from tests.test_api import new_chat, parse_sse, sign_in

make_client = test_api.make_client  # the same fixture as the API tests

LIMITS = Limits(chat=2, web=2, docs=2, uploads=2, news=1, message_chars=100, upload_mb=1, upload_pages=2, searches=3, signups=3)


@pytest.fixture
def limited(make_client):
    """A client with limits: returns (member, owner), two signed-in clients of one app."""

    def _make(*responses, limits=LIMITS, **kwargs):
        base = make_client(*responses, signed_in=False, **kwargs)
        services = base.app.state.services
        services.limits = limits
        app = create_app(services)
        owner, member = TestClient(app), TestClient(app)
        sign_in(owner, "owner")
        sign_in(member, "member")
        return member, owner

    return _make


def send(client, chat, content="hello", **extra):
    return client.post(f"/api/chats/{chat['id']}/messages", json={"content": content, **extra})


def left(client, kind):
    return client.get("/api/usage").json()["items"][kind]["left"]


def test_a_member_is_stopped_at_the_daily_limit_and_the_owner_is_not(limited):
    member, owner = limited(*[AIMessage("ok") for _ in range(5)])
    chat = new_chat(member)
    assert [send(member, chat).status_code for _ in range(2)] == [200, 200]
    refused = send(member, chat)
    assert refused.status_code == 429
    assert "used all 2 simple chat questions" in refused.json()["detail"]
    assert left(member, "chat") == 0

    # a new or deleted chat does not give questions back
    member.delete(f"/api/chats/{chat['id']}")
    assert send(member, new_chat(member)).status_code == 429

    theirs = new_chat(owner)
    assert [send(owner, theirs).status_code for _ in range(3)] == [200, 200, 200]
    assert owner.get("/api/usage").json()["owner"] is True
    assert left(owner, "chat") is None


def test_limits_reset_the_next_day(limited, monkeypatch):
    member, _ = limited(*[AIMessage("ok") for _ in range(3)])
    chat = new_chat(member)
    send(member, chat)
    send(member, chat)
    assert send(member, chat).status_code == 429
    monkeypatch.setattr(UsageStore, "today", lambda self: "2999-01-01")
    assert send(member, chat).status_code == 200


def test_long_messages_are_refused_without_using_a_question(limited):
    member, owner = limited(AIMessage("ok"))
    response = send(member, new_chat(member), "x" * 101)
    assert response.status_code == 413
    assert left(member, "chat") == 2
    assert send(owner, new_chat(owner), "x" * 101).status_code == 200


def test_web_searches_are_limited_for_the_whole_app(limited):
    searches = []
    replies = []
    for index in range(2):
        replies += [tool_call_message("tavily_search", {"query": f"q{index}"}, f"call_{index}"), AIMessage("answer")]
    member, _ = limited(*replies, limits=replace(LIMITS, searches=1, web=5), searches=searches)
    chat = new_chat(member, "web")

    assert send(member, chat, ask_before_search=False).status_code == 200
    assert searches == ["q0"]
    refused = send(member, chat, ask_before_search=False)
    assert refused.status_code == 429 and "web searches" in refused.json()["detail"]
    assert searches == ["q0"] and left(member, "web") == 4


def test_a_search_past_the_total_is_not_run(limited):
    searches = []
    member, _ = limited(
        tool_call_message("tavily_search", {"query": "one"}, "call_1"),
        tool_call_message("tavily_search", {"query": "two"}, "call_2"),
        AIMessage("answer"),
        limits=replace(LIMITS, searches=1),
        searches=searches,
    )
    events = parse_sse(send(member, new_chat(member, "web"), ask_before_search=False).text)
    assert searches == ["one"]
    assert any(data.get("text") == SEARCH_LIMIT_REACHED for name, data in events if name == "tool_result")


def test_the_real_search_tool_is_always_basic_even_when_wrapped():
    tool = get_tools("test-key")[0]
    assert tool.search_depth == "basic"
    calls = []

    class Recorder:
        def raw_results(self, **kwargs):
            calls.append(kwargs)
            return {"query": kwargs["query"], "results": [{"url": "https://example.com"}]}

    object.__setattr__(tool, "api_wrapper", Recorder())
    wrapped = limit_tool(tool, lambda config: True)
    assert wrapped.name == "tavily_search" and wrapped.args_schema is tool.args_schema
    message = wrapped.invoke({"type": "tool_call", "id": "1", "name": wrapped.name, "args": {"query": "q", "search_depth": "advanced"}})
    assert calls[0]["search_depth"] == "basic"
    assert '"results"' in message.content


def upload(client, chat, *files):
    return client.post(f"/api/chats/{chat['id']}/documents", files=[("files", (name, data)) for name, data in files])


def pdf(pages):
    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=100, height=100)
    buffer = BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


def test_upload_limits(limited):
    member, owner = limited()
    chat = new_chat(member, "docs")

    assert upload(member, chat, ("big.txt", b"x" * (1024 * 1024 + 1))).status_code == 413
    too_long = upload(member, chat, ("long.txt", b"x" * 6001))
    assert too_long.status_code == 400 and "too much text" in too_long.json()["detail"]
    too_many_pages = upload(member, chat, ("long.pdf", pdf(3)))
    assert too_many_pages.status_code == 400 and "3 pages" in too_many_pages.json()["detail"]
    assert left(member, "uploads") == 2  # refused files don't count

    assert upload(member, chat, ("a.txt", b"Alpha."), ("b.txt", b"Beta.")).status_code == 200
    refused = upload(member, chat, ("c.txt", b"Gamma."))
    assert refused.status_code == 429 and "file uploads" in refused.json()["detail"]

    assert upload(owner, new_chat(owner, "docs"), ("long.txt", b"x " * 4000)).status_code == 200


def test_sign_ups_are_limited_per_day(limited):
    member, _ = limited()  # 'member' was the first of the 3 allowed; the owner's account does not count
    for name, expected in (("second", 201), ("third", 201), ("fourth", 429)):
        response = member.post("/api/auth/register", json={"username": name, "password": "correct horse"})
        assert response.status_code == expected


def test_only_the_owner_saves_news(limited):
    member, owner = limited(AIMessage("member draft"), AIMessage("owner summary"))

    events = parse_sse(member.post("/api/news/runs", json={"frequency": "daily", "review": False}).text)
    assert ("preview", {"summary": "member draft"}) in events
    assert not any(name in ("saved", "interrupt") for name, _ in events)
    assert member.get("/api/news/daily").json()["markdown"] is None
    assert test_api.news_threads(member) == []
    assert member.post("/api/news/runs/news-x/resume", json={"action": "save"}).status_code == 403
    assert member.post("/api/news/runs", json={"frequency": "daily"}).status_code == 429

    events = parse_sse(owner.post("/api/news/runs", json={"frequency": "daily", "review": False}).text)
    assert any(name == "saved" for name, _ in events)
    assert "owner summary" in member.get("/api/news/daily").json()["markdown"]


def test_the_shipped_config_has_the_agreed_limits():
    limits = Config().get_limits()
    assert (limits.chat, limits.web, limits.docs, limits.uploads, limits.news) == (20, 10, 10, 3, 7)
    assert (limits.message_chars, limits.upload_mb, limits.upload_pages) == (4000, 5, 100)
    assert (limits.searches, limits.signups, limits.utc_offset_hours) == (30, 5, 5)


def test_counting_works_in_a_database_from_the_first_hosted_version(tmp_path):
    db_path = tmp_path / "app.db"
    old = sqlite3.connect(db_path)
    with old:
        old.execute("CREATE TABLE usage (id INTEGER PRIMARY KEY, user_id TEXT, kind TEXT, input_tokens INTEGER)")
        old.execute("INSERT INTO usage (user_id, kind, input_tokens) VALUES ('u', 'chat', 7)")
    usage = UsageStore(db_path)
    assert usage.take("u", "chat", 1)
    assert not usage.take("u", "chat", 1)
    assert old.execute("SELECT input_tokens FROM usage").fetchall() == [(7,)]  # the old records are kept
    old.close()
