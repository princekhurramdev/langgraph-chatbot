import pytest
from fastapi.testclient import TestClient
from langchain_core.embeddings import DeterministicFakeEmbedding
from langchain_core.messages import AIMessage

from src.langgraphagenticai.api.rate_limit import RateLimited, RateLimiter, Rule, format_wait
from src.langgraphagenticai.api.server import create_app
from src.langgraphagenticai.api.services import AppServices
from src.langgraphagenticai.api.settings import RateLimits
from src.langgraphagenticai.api.store import ChatStore
from tests.conftest import FakeChatModel
from tests.test_ai_news import ARTICLES, FakeTavily
from tests.test_api import parse_sse


class FakeClock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


# ---------- the limiter itself ----------

def test_allows_up_to_the_limit_then_blocks_until_the_window_passes():
    clock = FakeClock()
    limiter = RateLimiter(clock)
    rule = Rule("test", 2, 60, "Wait {wait}.")

    limiter.hit([(rule, "a")])
    clock.now += 10
    limiter.hit([(rule, "a")])
    with pytest.raises(RateLimited) as blocked:
        limiter.hit([(rule, "a")])
    assert blocked.value.retry_after == 50  # the first hit leaves the window 50 s from now
    assert str(blocked.value) == "Wait 50 seconds."

    limiter.hit([(rule, "b")])  # another visitor has their own allowance
    clock.now += 50
    limiter.hit([(rule, "a")])  # the first hit has left the window


def test_a_blocked_request_counts_against_no_rule():
    clock = FakeClock()
    limiter = RateLimiter(clock)
    per_visitor = Rule("visitor", 1, 60, "{wait}")
    shared = Rule("shared", 5, 60, "{wait}")

    limiter.hit([(per_visitor, "a"), (shared, "all")])
    for _ in range(3):
        with pytest.raises(RateLimited):
            limiter.hit([(per_visitor, "a"), (shared, "all")])
    for visitor in "bcde":  # the shared rule still has 4 places left
        limiter.hit([(per_visitor, visitor), (shared, "all")])
    with pytest.raises(RateLimited) as blocked:
        limiter.hit([(per_visitor, "f"), (shared, "all")])
    assert blocked.value.rule is shared


def test_zero_means_no_limit():
    limiter = RateLimiter(FakeClock())
    for _ in range(100):
        limiter.hit([(Rule("off", 0, 60, "{wait}"), "a")])


@pytest.mark.parametrize(
    ("seconds", "text"),
    [(1, "1 second"), (40, "40 seconds"), (60, "1 minute"), (150, "3 minutes"), (7200, "2 hours")],
)
def test_format_wait(seconds, text):
    assert format_wait(seconds) == text


# ---------- limits on the API ----------

@pytest.fixture
def make_limited_client(tmp_path):
    def _make(limits, responses=()):
        clock = FakeClock()
        model = FakeChatModel(messages=iter(responses))
        services = AppServices(
            store=ChatStore(tmp_path / "app.db"),
            models=["fake-model"],
            llm_factory=lambda name: model,
            embeddings_factory=lambda: DeterministicFakeEmbedding(size=32),
            index_dir=tmp_path / "indexes",
            news_dir=tmp_path / "news",
            openai_key=lambda: "test-key",
            tavily_key=lambda: "test-key",
            tavily_client=FakeTavily(ARTICLES),
            auto_title=False,
            limits=limits,
            limiter=RateLimiter(clock),
        )
        return TestClient(create_app(services)), clock

    return _make


def send(client, chat_id, text="hi", headers=None):
    return client.post(f"/api/chats/{chat_id}/messages", json={"content": text}, headers=headers or {})


def test_too_many_messages_get_429_with_retry_after(make_limited_client):
    client, clock = make_limited_client(RateLimits(messages_per_minute=2), [AIMessage("one"), AIMessage("two"), AIMessage("three")])
    chat_id = client.post("/api/chats", json={"mode": "chat"}).json()["id"]

    assert send(client, chat_id).status_code == 200
    assert send(client, chat_id).status_code == 200
    blocked = send(client, chat_id)
    assert blocked.status_code == 429
    assert blocked.headers["Retry-After"] == "60"
    assert blocked.json()["detail"] == "You've sent too many messages. Try again in 1 minute."

    clock.now += 60
    assert send(client, chat_id).status_code == 200


def test_daily_cap_is_shared_by_all_visitors(make_limited_client):
    client, _ = make_limited_client(
        RateLimits(daily_ai_request_cap=2, trust_proxy=True), [AIMessage("one"), AIMessage("two")]
    )
    chat_id = client.post("/api/chats", json={"mode": "chat"}).json()["id"]
    assert send(client, chat_id, headers={"X-Forwarded-For": "1.1.1.1"}).status_code == 200
    assert send(client, chat_id, headers={"X-Forwarded-For": "2.2.2.2"}).status_code == 200
    blocked = send(client, chat_id, headers={"X-Forwarded-For": "3.3.3.3"})
    assert blocked.status_code == 429 and "daily AI usage limit" in blocked.json()["detail"]


def test_forwarded_for_is_ignored_unless_trust_proxy_is_on(make_limited_client):
    client, _ = make_limited_client(RateLimits(messages_per_minute=1), [AIMessage("one")])
    chat_id = client.post("/api/chats", json={"mode": "chat"}).json()["id"]
    assert send(client, chat_id, headers={"X-Forwarded-For": "1.1.1.1"}).status_code == 200
    # A faked header doesn't give a fresh allowance: it's still the same connection.
    assert send(client, chat_id, headers={"X-Forwarded-For": "9.9.9.9"}).status_code == 429


def test_behind_a_proxy_only_the_last_forwarded_address_counts(make_limited_client):
    client, _ = make_limited_client(RateLimits(messages_per_minute=1, trust_proxy=True), [AIMessage("one"), AIMessage("two")])
    chat_id = client.post("/api/chats", json={"mode": "chat"}).json()["id"]
    assert send(client, chat_id, headers={"X-Forwarded-For": "5.5.5.5"}).status_code == 200
    # The visitor puts a fake address first; the proxy appends the real one (5.5.5.5).
    assert send(client, chat_id, headers={"X-Forwarded-For": "8.8.8.8, 5.5.5.5"}).status_code == 429
    assert send(client, chat_id, headers={"X-Forwarded-For": "6.6.6.6"}).status_code == 200


def test_long_messages_are_rejected_before_any_ai_call(make_limited_client):
    client, _ = make_limited_client(RateLimits(max_message_chars=10))  # the model would fail if called
    chat_id = client.post("/api/chats", json={"mode": "chat"}).json()["id"]
    response = send(client, chat_id, "x" * 11)
    assert response.status_code == 400 and "too long" in response.json()["detail"]


def test_upload_limit(make_limited_client):
    client, _ = make_limited_client(RateLimits(uploads_per_hour=1))
    chat_id = client.post("/api/chats", json={"mode": "docs"}).json()["id"]

    def upload(name):
        return client.post(f"/api/chats/{chat_id}/documents", files={"files": (name, b"Some text.", "text/plain")})

    assert upload("a.txt").status_code == 200
    blocked = upload("b.txt")
    assert blocked.status_code == 429 and blocked.headers["Retry-After"] == "3600"


def test_news_cooldown_is_per_frequency(make_limited_client):
    client, clock = make_limited_client(
        RateLimits(news_cooldown_seconds=300), [AIMessage("daily"), AIMessage("weekly"), AIMessage("daily again")]
    )
    start = lambda frequency: client.post("/api/news/runs", json={"frequency": frequency})

    assert ("saved", {"frequency": "daily", "location": "AINews/daily_summary.md"}) in parse_sse(start("daily").text)
    blocked = start("daily")
    assert blocked.status_code == 429
    assert blocked.json()["detail"] == "The daily news was fetched recently. Try again in 5 minutes."
    assert blocked.json()["retry_after"] == 300
    assert start("weekly").status_code == 200  # weekly has its own cooldown

    clock.now += 300
    assert start("daily").status_code == 200


def test_news_runs_per_day(make_limited_client):
    client, _ = make_limited_client(
        RateLimits(news_cooldown_seconds=0, news_runs_per_day=2), [AIMessage("a"), AIMessage("b")]
    )
    start = lambda frequency: client.post("/api/news/runs", json={"frequency": frequency})
    assert start("daily").status_code == 200
    assert start("weekly").status_code == 200
    blocked = start("monthly")
    assert blocked.status_code == 429 and "news fetch limit" in blocked.json()["detail"]


def test_only_one_news_run_per_frequency_at_a_time(make_limited_client):
    client, _ = make_limited_client(RateLimits.off(), [AIMessage("a")])
    services = client.app.state.services

    assert services.start_news_run("daily")  # pretend a daily run is in progress
    busy = client.post("/api/news/runs", json={"frequency": "daily"})
    assert busy.status_code == 409 and "already in progress" in busy.json()["detail"]

    services.finish_news_run("daily")
    assert ("saved", {"frequency": "daily", "location": "AINews/daily_summary.md"}) in parse_sse(client.post("/api/news/runs", json={"frequency": "daily"}).text)
    assert services.start_news_run("daily")  # the finished run released the lock


def test_reading_is_never_limited(make_limited_client):
    client, _ = make_limited_client(RateLimits(messages_per_minute=1, daily_ai_request_cap=1))
    for _ in range(30):
        assert client.get("/api/chats").status_code == 200
        assert client.get("/api/news/daily").status_code == 200
