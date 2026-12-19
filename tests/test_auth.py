import sqlite3

import pytest

from src.langgraphagenticai.api import settings
from src.langgraphagenticai.api.auth import SESSION_COOKIE, AuthStore, LoginThrottle, hash_password, verify_password
from src.langgraphagenticai.api.store import ChatStore
from tests import test_api
from tests.test_api import new_chat, sign_in

make_client = test_api.make_client  # the same fixture as the API tests


def test_passwords_are_salted_hashes():
    first, second = hash_password("correct horse"), hash_password("correct horse")
    assert first != second and "correct horse" not in first
    assert verify_password("correct horse", first)
    assert not verify_password("wrong horse", first)
    assert not verify_password("correct horse", "not-a-hash")


def test_everything_but_sign_in_needs_a_session(make_client):
    client = make_client(signed_in=False)
    assert client.get("/api/chats").status_code == 401
    assert client.get("/api/config").status_code == 401
    assert client.get("/api/news/daily").status_code == 401
    assert client.get("/api/auth/me").status_code == 401
    assert client.get("/api/auth/status").json() == {"has_users": False}


def test_register_login_logout(make_client):
    client = make_client(signed_in=False)
    created = client.post("/api/auth/register", json={"username": "Ada", "email": "ada@example.com", "password": "pass word 1"})
    assert created.status_code == 201
    assert created.json()["username"] == "Ada"
    assert "password" not in created.text and "hash" not in created.text
    assert client.get("/api/auth/me").json()["username"] == "Ada"

    assert client.post("/api/auth/logout").status_code == 204
    assert client.get("/api/chats").status_code == 401

    wrong = client.post("/api/auth/login", json={"login": "ada", "password": "nope nope"})
    assert wrong.status_code == 401
    by_email = client.post("/api/auth/login", json={"login": "ADA@example.com", "password": "pass word 1"})
    assert by_email.status_code == 200
    assert client.get("/api/chats").status_code == 200


def test_remember_me_sets_a_lasting_cookie(make_client):
    client = make_client(signed_in=False)
    client.post("/api/auth/register", json={"username": "ada", "password": "pass word 1"})
    client.post("/api/auth/logout")

    short = client.post("/api/auth/login", json={"login": "ada", "password": "pass word 1"})
    assert "Max-Age" not in short.headers["set-cookie"]
    assert "HttpOnly" in short.headers["set-cookie"] and "samesite=lax" in short.headers["set-cookie"].lower()
    lasting = client.post("/api/auth/login", json={"login": "ada", "password": "pass word 1", "remember": True})
    assert "Max-Age=2592000" in lasting.headers["set-cookie"]


@pytest.mark.parametrize(
    "details, message",
    [
        ({"username": "ab", "password": "long enough"}, "Username"),
        ({"username": "has space", "password": "long enough"}, "Username"),
        ({"username": "ada", "password": "short"}, "at least 8"),
        ({"username": "ada", "email": "not-an-email", "password": "long enough"}, "email"),
    ],
)
def test_bad_sign_up_details_are_explained(make_client, details, message):
    response = make_client(signed_in=False).post("/api/auth/register", json=details)
    assert response.status_code == 400 and message in response.json()["detail"]


def test_names_and_emails_are_unique_ignoring_case(make_client):
    client = make_client(signed_in=False)
    client.post("/api/auth/register", json={"username": "ada", "email": "a@x.io", "password": "pass word 1"})
    assert "username" in client.post("/api/auth/register", json={"username": "ADA", "password": "pass word 1"}).json()["detail"]
    assert "email" in client.post("/api/auth/register", json={"username": "bob", "email": "A@X.io", "password": "pass word 1"}).json()["detail"]


def test_each_account_sees_only_its_own_chats(make_client):
    ada = make_client()
    chat = new_chat(ada)

    bob = make_client()  # same database, different browser
    bob.post("/api/auth/register", json={"username": "bob", "password": "pass word 2"})
    assert bob.get("/api/chats").json() == []
    assert bob.get(f"/api/chats/{chat['id']}/messages").status_code == 404
    assert bob.patch(f"/api/chats/{chat['id']}", json={"title": "mine now"}).status_code == 404
    assert bob.delete(f"/api/chats/{chat['id']}").status_code == 404
    assert bob.post(f"/api/chats/{chat['id']}/messages", json={"content": "hi"}).status_code == 404
    assert [c["id"] for c in ada.get("/api/chats").json()] == [chat["id"]]


def test_the_first_account_gets_the_chats_made_before_accounts_existed(tmp_path, make_client):
    ChatStore(tmp_path / "app.db").create("chat", "fake-model", title="From before")  # no account yet

    first = make_client()
    assert [c["title"] for c in first.get("/api/chats").json()] == ["From before"]
    second = make_client(signed_in=False)
    sign_in(second, "second", "pass word 2")
    assert second.get("/api/chats").json() == []


def test_old_databases_get_the_user_column(tmp_path):
    db = tmp_path / "old.db"
    conn = sqlite3.connect(db)
    conn.execute(
        "CREATE TABLE chats (id TEXT PRIMARY KEY, title TEXT NOT NULL, mode TEXT NOT NULL, model TEXT NOT NULL, "
        "created_at REAL NOT NULL, updated_at REAL NOT NULL)"
    )
    conn.execute("INSERT INTO chats VALUES ('c1', 'Old', 'chat', 'm', 1, 1)")
    conn.commit()
    conn.close()
    store = ChatStore(db)
    assert store.claim_unowned("u1") == 1
    assert [c["id"] for c in store.list("u1")] == ["c1"]


def test_repeated_wrong_passwords_lock_the_name_for_a_while(make_client):
    client = make_client(signed_in=False)
    client.post("/api/auth/register", json={"username": "ada", "password": "pass word 1"})
    client.post("/api/auth/logout")
    for _ in range(LoginThrottle.MAX_FAILURES):
        assert client.post("/api/auth/login", json={"login": "ada", "password": "wrong one"}).status_code == 401
    locked = client.post("/api/auth/login", json={"login": "ada", "password": "pass word 1"})
    assert locked.status_code == 429 and "Try again" in locked.json()["detail"]


def test_sessions_are_stored_hashed_and_reset_signs_out(tmp_path):
    auth = AuthStore(tmp_path / "a.db")
    user = auth.create_user("ada", "", "pass word 1")
    token, _ = auth.create_session(user["id"], remember=False)
    stored = auth._conn.execute("SELECT token_hash FROM sessions").fetchone()[0]
    assert token not in stored
    assert auth.user_for_token(token)["username"] == "ada"

    auth.set_password("ada", "new pass word")
    assert auth.user_for_token(token) is None
    assert auth.authenticate("ada", "new pass word") is not None
    assert auth.authenticate("ada", "pass word 1") is None


def test_a_forged_cookie_is_refused(make_client):
    client = make_client(signed_in=False)
    client.cookies.set(SESSION_COOKIE, "made-up")
    assert client.get("/api/chats").status_code == 401


def test_reset_password_command(tmp_path, monkeypatch, capsys):
    from src.langgraphagenticai import reset_password
    from src.langgraphagenticai.api import settings

    AuthStore(tmp_path / "app.db").create_user("ada", "", "pass word 1")
    monkeypatch.setattr(settings, "DATA_DIR", tmp_path)
    monkeypatch.setattr(reset_password.getpass, "getpass", lambda prompt: "brand new pass")
    assert reset_password.main(["ada"]) == 0
    assert AuthStore(tmp_path / "app.db").authenticate("ada", "brand new pass") is not None
    assert reset_password.main(["nobody"]) == 1
    assert "No account" in capsys.readouterr().out


def test_server_settings_are_read_from_the_environment(monkeypatch):
    monkeypatch.setenv("ALLOWED_HOSTS", " app.example.com, ,203.0.113.5 ")
    assert settings.env_list("ALLOWED_HOSTS") == ["app.example.com", "203.0.113.5"]
    monkeypatch.setenv("ALLOW_SIGNUP", "False")
    assert settings.env_flag("ALLOW_SIGNUP", True) is False
    monkeypatch.delenv("ALLOW_SIGNUP")
    assert settings.env_flag("ALLOW_SIGNUP", True) is True


def test_only_listed_host_names_are_answered(make_client, monkeypatch):
    monkeypatch.setattr(settings, "ALLOWED_HOSTS", [*settings.ALLOWED_HOSTS, "app.example.com"])
    client = make_client(signed_in=False)
    assert client.get("/api/auth/status", headers={"host": "app.example.com"}).status_code == 200
    assert client.get("/api/auth/status", headers={"host": "other.example.com"}).status_code == 400


def test_secure_cookie_when_served_over_https(make_client, monkeypatch):
    monkeypatch.setattr(settings, "SECURE_COOKIES", True)
    created = make_client(signed_in=False).post("/api/auth/register", json={"username": "ada", "password": "pass word 1"})
    assert "Secure" in created.headers["set-cookie"]


def test_closed_sign_up_still_allows_the_first_account(make_client, monkeypatch):
    monkeypatch.setattr(settings, "ALLOW_SIGNUP", False)
    client = make_client(signed_in=False)
    assert client.post("/api/auth/register", json={"username": "ada", "password": "pass word 1"}).status_code == 201
    second = client.post("/api/auth/register", json={"username": "bob", "password": "pass word 2"})
    assert second.status_code == 403 and "closed" in second.json()["detail"]
