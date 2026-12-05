"""Login: every API call needs a valid sign-in, and each user only sees their own chats."""

import pytest
from fastapi.testclient import TestClient
from langchain_core.embeddings import DeterministicFakeEmbedding

from src.langgraphagenticai.api import settings
from src.langgraphagenticai.api.auth import AuthError, User
from src.langgraphagenticai.api.server import create_app
from src.langgraphagenticai.api.services import AppServices
from src.langgraphagenticai.api.store import ChatStore
from tests.conftest import FakeChatModel

TOKENS = {"token-ana": User("ana-id", "ana@example.com"), "token-ben": User("ben-id", "ben@example.com")}


class FakeAuth:
    """Stands in for SupabaseAuth: two known tokens, everything else is rejected."""

    url = "https://example.supabase.co"
    publishable_key = "sb_publishable_test"

    def verify(self, token):
        if token not in TOKENS:
            raise AuthError("Sign in to continue.")
        return TOKENS[token]


@pytest.fixture
def client(tmp_path):
    model = FakeChatModel(messages=iter(["Hello!"] * 10))
    services = AppServices(
        store=ChatStore(tmp_path / "app.db"),
        models=["fake-model"],
        llm_factory=lambda name: model,
        embeddings_factory=lambda: DeterministicFakeEmbedding(size=32),
        index_dir=tmp_path / "indexes",
        news_dir=tmp_path / "news",
        openai_key=lambda: "test-key",
        tavily_key=lambda: "test-key",
        auto_title=False,
        auth=FakeAuth(),
    )
    return TestClient(create_app(services))


def as_user(token):
    return {"Authorization": f"Bearer {token}"}


def test_config_is_public_and_tells_the_app_how_to_sign_in(client):
    body = client.get("/api/config").json()
    assert body["auth"] == {
        "enabled": True,
        "supabase_url": "https://example.supabase.co",
        "publishable_key": "sb_publishable_test",
    }


@pytest.mark.parametrize("headers", [{}, as_user("wrong"), {"Authorization": "token-ana"}])
def test_api_needs_a_valid_sign_in(client, headers):
    for method, path in [("get", "/api/chats"), ("get", "/api/usage"), ("get", "/api/news/daily")]:
        response = getattr(client, method)(path, headers=headers)
        assert response.status_code == 401, path
        assert "sign in" in response.json()["detail"].lower()


def test_each_user_sees_only_their_own_chats(client):
    chat = client.post("/api/chats", json={"mode": "chat"}, headers=as_user("token-ana")).json()
    assert chat["user_id"] == "ana-id"

    assert [c["id"] for c in client.get("/api/chats", headers=as_user("token-ana")).json()] == [chat["id"]]
    assert client.get("/api/chats", headers=as_user("token-ben")).json() == []

    # Someone else's chat looks like it doesn't exist.
    for method, path in [
        ("get", f"/api/chats/{chat['id']}/messages"),
        ("patch", f"/api/chats/{chat['id']}"),
        ("delete", f"/api/chats/{chat['id']}"),
        ("post", f"/api/chats/{chat['id']}/messages"),
    ]:
        kwargs = {"json": {"title": "x"} if method == "patch" else {"content": "hi"}} if method in ("patch", "post") else {}
        assert getattr(client, method)(path, headers=as_user("token-ben"), **kwargs).status_code == 404, path

    assert client.get(f"/api/chats/{chat['id']}/messages", headers=as_user("token-ana")).status_code == 200


def test_usage_is_recorded_per_user(client):
    chat = client.post("/api/chats", json={"mode": "chat"}, headers=as_user("token-ana")).json()
    client.post(f"/api/chats/{chat['id']}/messages", json={"content": "Hi"}, headers=as_user("token-ana"))
    store = client.app.state.services.store
    store.record_usage("chat", chat["id"], "fake-model", 10, 5, user_id="ana-id")

    ana = client.get("/api/usage", headers=as_user("token-ana")).json()
    ben = client.get("/api/usage", headers=as_user("token-ben")).json()
    assert ana["all_time"]["input_tokens"] >= 10
    assert ben["all_time"]["requests"] == 0


def test_login_is_off_without_supabase_settings(monkeypatch):
    for name in ("SUPABASE_URL", "SUPABASE_PUBLISHABLE_KEY", "SUPABASE_ANON_KEY"):
        monkeypatch.delenv(name, raising=False)
    assert settings.auth_enabled() is False

    monkeypatch.setenv("SUPABASE_URL", "https://example.supabase.co")
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", "sb_publishable_test")
    assert settings.auth_enabled() is True
    monkeypatch.setenv("AUTH_REQUIRED", "false")
    assert settings.auth_enabled() is False


def test_supabase_auth_checks_signature_audience_and_expiry(monkeypatch):
    import time

    import jwt
    from cryptography.hazmat.primitives.asymmetric import ec

    from src.langgraphagenticai.api.auth import SupabaseAuth

    key = ec.generate_private_key(ec.SECP256R1())
    other_key = ec.generate_private_key(ec.SECP256R1())
    auth = SupabaseAuth("https://example.supabase.co", "sb_publishable_test")
    public_jwk = jwt.PyJWK.from_json(jwt.algorithms.ECAlgorithm.to_jwk(key.public_key()), algorithm="ES256")
    monkeypatch.setattr(auth._jwks, "get_signing_key_from_jwt", lambda token: public_jwk)

    def token(signing_key=key, **claims):
        body = {"sub": "ana-id", "email": "ana@example.com", "aud": "authenticated", "exp": time.time() + 600, **claims}
        return jwt.encode(body, signing_key, algorithm="ES256")

    assert auth.verify(token()) == User("ana-id", "ana@example.com")
    for bad in (token(aud="anon"), token(exp=time.time() - 10), token(signing_key=other_key), "not-a-token", ""):
        with pytest.raises(AuthError):
            auth.verify(bad)
