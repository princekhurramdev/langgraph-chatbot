"""FastAPI backend for the ChatGPT-style React UI.

Run (dev):  python -m uvicorn src.langgraphagenticai.api.server:create_app --factory --port 8000
"""

import threading
import uuid
import weakref
from typing import Annotated

from fastapi import Depends, FastAPI, File, HTTPException, Query, Request, Response, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from langchain_core.messages import HumanMessage
from langgraph.types import Command
from pydantic import BaseModel, Field

from src.langgraphagenticai.api import settings
from src.langgraphagenticai.api.auth import SESSION_COOKIE, AuthStore, LoginThrottle
from src.langgraphagenticai.api.chat_locks import ChatLocks
from src.langgraphagenticai.api.limits import EVERYONE, MEMBER_KINDS, UsageStore
from src.langgraphagenticai.api.services import AppServices, default_services
from src.langgraphagenticai.api.store import DEFAULT_TITLE
from src.langgraphagenticai.api.streaming import (
    chat_usage,
    history_from_messages,
    pending_interrupt,
    read_thread,
    run_events,
    sse,
)
from src.langgraphagenticai.news_archive import entry_path, is_entry, list_entries, migrate_legacy_files
from src.langgraphagenticai.nodes.ai_news_node import DEFAULT_NEWS_TOPIC, MAX_TOPIC_LENGTH
from src.langgraphagenticai.rag.loader import SUPPORTED_EXTENSIONS
from src.langgraphagenticai.utils import message_text, read_text_file

MODE_INFO = [
    {"id": "chat", "label": "Chat", "description": "Talk with the model"},
    {"id": "web", "label": "Web search", "description": "Searches the web when needed"},
    {"id": "docs", "label": "Docs", "description": "Answers from files you upload"},
]
TITLE_PROMPT = (
    "Write a short title of 3 to 6 words for a conversation that starts with the message below. "
    "Reply with the title only, no quotes and no trailing punctuation.\n\nMessage: {content}"
)
NEWS_RUN_PREFIX = "news-"
TITLE_WAIT_SECONDS = 3  # the title usually finishes before the reply; never wait longer than this
MAX_UPLOAD_FILES = 20
MAX_UPLOAD_MB = 25  # per file
UPLOAD_READ_CHUNK = 1024 * 1024
CHAT_BUSY = "This chat is still answering. Wait for it to finish, then try again."
SIGN_IN_FIRST = "Sign in first."
SEARCHES_USED_UP = "The app has used all its web searches for today. Try again tomorrow."
OWNER_SAVES_NEWS = "Only the owner of this app can save news."
OPEN_API_PATHS = ("/api/auth/",)  # everything else under /api needs a signed-in user


class Register(BaseModel):
    username: str = Field(max_length=64)
    email: str = Field(default="", max_length=254)
    password: str = Field(max_length=400)
    remember: bool = True


class Login(BaseModel):
    login: str = Field(min_length=1, max_length=254)  # username or email
    password: str = Field(min_length=1, max_length=400)
    remember: bool = False


class CreateChat(BaseModel):
    mode: str = "chat"
    model: str | None = None
    instructions: str = Field(default="", max_length=4000)


class UpdateChat(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=120)
    mode: str | None = None
    model: str | None = None
    instructions: str | None = Field(default=None, max_length=4000)


class SendMessage(BaseModel):
    content: str = Field(min_length=1)
    model: str | None = None
    ask_before_search: bool = True


class ResumeChat(BaseModel):
    approved: bool
    model: str | None = None
    ask_before_search: bool = True


class StartNews(BaseModel):
    frequency: str
    review: bool = True
    model: str | None = None
    topic: str | None = Field(default=None, max_length=MAX_TOPIC_LENGTH)


class ResumeNews(BaseModel):
    action: str  # "save" | "discard"
    summary: str | None = None
    model: str | None = None


def create_app(services: AppServices | None = None) -> FastAPI:
    services = services or default_services()
    app = FastAPI(title="LangGraph AI Assistant")
    app.state.services = services
    store = services.store
    auth = AuthStore(store.db_path)
    throttle = LoginThrottle()
    app.state.auth = auth
    limits = services.limits
    usage = UsageStore(store.db_path, limits.utc_offset_hours)
    app.state.usage = usage

    def take_search(config):
        """Count one web search. The owner's searches count towards the total but are never refused."""
        unlimited = config.get("configurable", {}).get("unlimited")
        return usage.take(EVERYONE, "search", 0 if unlimited else limits.searches)

    services.take_search = take_search

    # Added first, so it runs innermost: after the host check and CORS.
    @app.middleware("http")
    async def require_sign_in(request: Request, call_next):
        path = request.url.path
        if path.startswith("/api/") and not path.startswith(OPEN_API_PATHS) and request.method != "OPTIONS":
            user = auth.user_for_token(request.cookies.get(SESSION_COOKIE))
            if user is None:
                return JSONResponse({"detail": SIGN_IN_FIRST}, status_code=401)
            request.state.user = user
        return await call_next(request)

    app.add_middleware(TrustedHostMiddleware, allowed_hosts=settings.ALLOWED_HOSTS)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
        allow_methods=["*"],
        allow_headers=["*"],
        allow_credentials=True,
    )
    chat_locks = ChatLocks()
    app.state.chat_locks = chat_locks
    # Old one-file summaries move to AINews/{frequency}/YYYY-MM-DD.md; unfinished news runs are dropped.
    migrate_legacy_files(services.news_dir, settings.NEWS_FREQUENCIES)
    store.delete_threads(NEWS_RUN_PREFIX)

    # ---------- helpers ----------
    def signed_in_user(request: Request) -> dict:
        user = getattr(request.state, "user", None)
        if user is None:
            raise HTTPException(401, SIGN_IN_FIRST)
        return user

    User = Annotated[dict, Depends(signed_in_user)]

    def is_owner(user):
        return user["id"] == auth.owner_id(settings.OWNER_USERNAME)

    def spend(user, kind, amount=1):
        """Count a member's use for today, or refuse with a 429 once their limit is reached."""
        limit = 0 if is_owner(user) else getattr(limits, kind)
        if usage.take(user["id"], kind, limit, amount):
            return
        left = max(limit - usage.used(user["id"], kind), 0)
        if left:
            message = f"You have {left} of {limit} {MEMBER_KINDS[kind]} left today. Choose fewer files."
        else:
            message = f"You've used all {limit} {MEMBER_KINDS[kind]} for today. Try again tomorrow."
        raise HTTPException(429, message)

    def require_searches_left(user):
        if limits.searches and not is_owner(user) and usage.used(EVERYONE, "search") >= limits.searches:
            raise HTTPException(429, SEARCHES_USED_UP)

    def get_chat_or_404(chat_id, user):
        chat = store.get(chat_id)
        if chat is None or chat.get("user_id") != user["id"]:  # someone else's chat looks the same as no chat
            raise HTTPException(404, "Chat not found")
        return chat

    def start_session(response, user, remember):
        token, max_age = auth.create_session(user["id"], remember)
        response.set_cookie(SESSION_COOKIE, token, max_age=max_age, httponly=True, samesite="lax", path="/", secure=settings.SECURE_COOKIES)
        return user

    def pick_model(model):
        model = model or services.models[0]
        if model not in services.models:
            raise HTTPException(400, f"Unknown model: {model}")
        return model

    def require_keys(usecase):
        if not services.openai_key():
            raise HTTPException(400, "OPENAI_API_KEY is not set in the server's .env file.")
        if usecase in ("Chatbot with Web", "AI News") and not services.tavily_key():
            raise HTTPException(400, "TAVILY_API_KEY is not set in the server's .env file.")

    def chat_graph(chat, model, ask_before_search):
        usecase = settings.CHAT_MODES[chat["mode"]]
        require_keys(usecase)
        if chat["mode"] == "docs" and services.get_index(chat["id"])[0] is None:
            raise HTTPException(400, "Upload at least one document to this chat first.")
        return services.graph(usecase, model, ask_before_search=ask_before_search, chat_id=chat["id"])

    def chat_config(chat, user):
        configurable = {"thread_id": chat["id"], "instructions": chat.get("instructions") or ""}
        return {"configurable": {**configurable, "unlimited": is_owner(user)}}

    def lock_chat(chat_id):
        token = chat_locks.acquire(chat_id)
        if token is None:
            raise HTTPException(409, CHAT_BUSY)
        return lambda: chat_locks.release(chat_id, token)

    def stream(events, on_finish=None):
        """
        Stream (event, data) pairs as SSE. on_finish runs once when the stream ends, is
        stopped by the client, or is never started (then when the generator is garbage collected).
        """

        def body():
            try:
                for event, data in events:
                    yield sse(event, data)
            except Exception as error:  # surface errors to the UI instead of a broken stream
                yield sse("error", {"message": str(error)})
            finally:
                # Stop the run and let it clean up (e.g. save a stopped reply) before the chat lock is freed.
                events.close()
                if on_finish:
                    on_finish()
            yield sse("done", {})

        generator = body()
        if on_finish:
            weakref.finalize(generator, on_finish)
        return StreamingResponse(
            generator,
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    def make_title(content):
        try:
            reply = services.llm_factory(services.title_model).invoke(TITLE_PROMPT.format(content=content[:1000]))
            title = message_text(reply).strip().strip('"\'').rstrip(".")
            return title[:80] or None
        except Exception:
            return None

    def start_title(chat_id, content, provisional_title):
        """Write a short AI title in a background thread. It only replaces the provisional title, never a rename."""

        def work():
            title = make_title(content)
            current = store.get(chat_id)
            if title and current and current["title"] == provisional_title:
                store.update(chat_id, title=title)
                job.title = title

        job = threading.Thread(target=work, daemon=True)
        job.title = None
        job.start()
        return job

    def usage_of(graph, config):
        return chat_usage(graph.get_state(config).values.get("messages", []), services.prices)

    # ---------- accounts ----------
    @app.get("/api/auth/status")
    def auth_status():
        return {"has_users": auth.count_users() > 0}

    @app.get("/api/auth/me")
    def me(request: Request):
        user = auth.user_for_token(request.cookies.get(SESSION_COOKIE))
        if user is None:
            raise HTTPException(401, SIGN_IN_FIRST)
        return user

    @app.post("/api/auth/register", status_code=201)
    def register(body: Register, response: Response):
        first = auth.count_users() == 0
        if not first and not settings.ALLOW_SIGNUP:
            raise HTTPException(403, "Sign-up is closed.")
        try:
            if not first and not usage.take(EVERYONE, "signups", limits.signups):
                raise HTTPException(429, "Too many new accounts today. Try again tomorrow.")
            user = auth.create_user(body.username, body.email, body.password)
        except ValueError as error:
            if not first:
                usage.give_back(EVERYONE, "signups")
            raise HTTPException(400, str(error)) from error
        if first:  # chats from before accounts existed belong to the first account
            store.claim_unowned(user["id"])
        return start_session(response, user, body.remember)

    @app.post("/api/auth/login")
    def login(body: Login, response: Response):
        wait = throttle.seconds_locked(body.login)
        if wait:
            raise HTTPException(429, f"Too many wrong passwords. Try again in {wait} seconds.")
        user = auth.authenticate(body.login, body.password)
        if user is None:
            throttle.failed(body.login)
            raise HTTPException(401, "Wrong username, email or password.")
        throttle.succeeded(body.login)
        return start_session(response, user, body.remember)

    @app.post("/api/auth/logout", status_code=204)
    def logout(request: Request, response: Response):
        auth.delete_session(request.cookies.get(SESSION_COOKIE))
        response.delete_cookie(SESSION_COOKIE, path="/")

    # ---------- config ----------
    @app.get("/api/config")
    def get_config():
        return {
            "models": services.models,
            "modes": MODE_INFO,
            "upload_types": [f".{ext}" for ext in SUPPORTED_EXTENSIONS],
            "keys": {"openai": bool(services.openai_key()), "tavily": bool(services.tavily_key())},
            "news_default_topic": DEFAULT_NEWS_TOPIC,
        }

    @app.get("/api/usage")
    def get_usage(user: User):
        """What this account may still do today. A null limit means no limit."""
        owner = is_owner(user)
        items = {}
        for kind in MEMBER_KINDS:
            limit = None if owner else getattr(limits, kind) or None
            used = usage.used(user["id"], kind)
            items[kind] = {"limit": limit, "left": None if limit is None else max(limit - used, 0)}
        searches_left = None
        if limits.searches and not owner:
            searches_left = max(limits.searches - usage.used(EVERYONE, "search"), 0)
        return {
            "owner": owner,
            "items": items,
            "searches_left": searches_left,
            "message_chars": None if owner else limits.message_chars or None,
        }

    # ---------- chats ----------
    @app.get("/api/chats")
    def list_chats(user: User):
        return store.list(user["id"])

    @app.post("/api/chats", status_code=201)
    def create_chat(body: CreateChat, user: User):
        if body.mode not in settings.CHAT_MODES:
            raise HTTPException(400, f"Unknown mode: {body.mode}")
        return store.create(body.mode, pick_model(body.model), instructions=body.instructions.strip(), user_id=user["id"])

    @app.patch("/api/chats/{chat_id}")
    def update_chat(chat_id: str, body: UpdateChat, user: User):
        get_chat_or_404(chat_id, user)
        if body.mode is not None and body.mode not in settings.CHAT_MODES:
            raise HTTPException(400, f"Unknown mode: {body.mode}")
        if body.model is not None:
            pick_model(body.model)
        return store.update(chat_id, **body.model_dump(exclude_none=True))

    @app.delete("/api/chats/{chat_id}", status_code=204)
    def delete_chat(chat_id: str, user: User):
        get_chat_or_404(chat_id, user)
        if chat_locks.is_running(chat_id):
            raise HTTPException(409, CHAT_BUSY)
        store.delete(chat_id)
        services.delete_chat_data(chat_id)

    @app.get("/api/chats/{chat_id}/messages")
    def get_messages(chat_id: str, user: User):
        chat = get_chat_or_404(chat_id, user)
        messages, pending = read_thread(store.checkpointer, chat_id)
        return {
            "chat": chat,
            "usage": chat_usage(messages, services.prices),
            "items": history_from_messages(messages),
            "pending": pending,
            "documents": services.list_documents(chat_id),
        }

    @app.post("/api/chats/{chat_id}/messages")
    def send_message(chat_id: str, body: SendMessage, user: User):
        chat = get_chat_or_404(chat_id, user)
        if limits.message_chars and len(body.content) > limits.message_chars and not is_owner(user):
            raise HTTPException(413, f"Your message is too long. The most allowed is {limits.message_chars:,} characters.")
        model = pick_model(body.model or chat["model"])
        graph = chat_graph(chat, model, body.ask_before_search)
        config = chat_config(chat, user)
        release = lock_chat(chat_id)
        try:
            if pending_interrupt(graph, config) is not None:
                raise HTTPException(409, "Answer the pending approval first.")
            if chat["mode"] == "web":
                require_searches_left(user)
            spend(user, chat["mode"])
            first_message = chat["title"] == DEFAULT_TITLE
            provisional_title = body.content[:60]
            store.update(chat_id, model=model, **({"title": provisional_title} if first_message else {}))
        except Exception:
            release()
            raise

        def events():
            # The title is written by the cheap title model at the same time as the reply,
            # so it never holds up the end of the stream.
            title_job = start_title(chat_id, body.content, provisional_title) if first_message and services.auto_title else None
            yield from run_events(graph, {"messages": [HumanMessage(content=body.content)]}, config, save_partial=True)
            yield "usage", usage_of(graph, config)
            if title_job:
                title_job.join(timeout=TITLE_WAIT_SECONDS)
                if title_job.title:
                    yield "title", {"title": title_job.title}

        return stream(events(), on_finish=release)

    @app.post("/api/chats/{chat_id}/resume")
    def resume_chat(chat_id: str, body: ResumeChat, user: User):
        chat = get_chat_or_404(chat_id, user)
        model = pick_model(body.model or chat["model"])
        graph = chat_graph(chat, model, body.ask_before_search)
        config = chat_config(chat, user)
        release = lock_chat(chat_id)
        try:
            if pending_interrupt(graph, config) is None:
                raise HTTPException(409, "Nothing is waiting for approval.")
            store.update(chat_id)
        except Exception:
            release()
            raise
        def events():
            yield from run_events(graph, Command(resume={"approved": body.approved}), config, save_partial=True)
            yield "usage", usage_of(graph, config)

        return stream(events(), on_finish=release)

    @app.post("/api/chats/{chat_id}/documents")
    def upload_documents(chat_id: str, user: User, files: list[UploadFile] = File(...)):
        chat = get_chat_or_404(chat_id, user)
        if chat["mode"] != "docs":
            raise HTTPException(400, "Documents can only be added to Docs chats.")
        require_keys("Chat with Docs")
        if len(files) > MAX_UPLOAD_FILES:
            raise HTTPException(400, f"Upload at most {MAX_UPLOAD_FILES} files at a time.")
        owner = is_owner(user)
        max_mb = MAX_UPLOAD_MB if owner else limits.upload_mb or MAX_UPLOAD_MB
        payload = []
        for upload in files:
            name = upload.filename or "document"
            if not name.lower().endswith(tuple(f".{ext}" for ext in SUPPORTED_EXTENSIONS)):
                raise HTTPException(400, f"Unsupported file type: {name}")
            payload.append((name, read_limited(upload, name, max_mb)))
        spend(user, "uploads", len(payload))
        added = False
        try:
            names, chunks = services.add_documents(chat_id, payload, max_pages=0 if owner else limits.upload_pages)
            added = True
        except ValueError as error:
            raise HTTPException(400, str(error)) from error
        finally:
            if not added:  # a file that was refused doesn't count
                usage.give_back(user["id"], "uploads", len(payload))
        store.update(chat_id)
        return {"documents": names, "chunks": chunks}

    def read_limited(upload, name, max_mb):
        """Read an uploaded file, refusing it as soon as it passes max_mb."""
        limit = max_mb * 1024 * 1024
        data = bytearray()
        while chunk := upload.file.read(UPLOAD_READ_CHUNK):
            data += chunk
            if len(data) > limit:
                raise HTTPException(413, f"{name} is larger than {max_mb} MB.")
        return bytes(data)

    @app.delete("/api/chats/{chat_id}/documents/{name}")
    def remove_document(chat_id: str, name: str, user: User):
        get_chat_or_404(chat_id, user)
        if chat_locks.is_running(chat_id):
            raise HTTPException(409, CHAT_BUSY)
        try:
            remaining = services.remove_document(chat_id, name)
        except KeyError as error:
            raise HTTPException(404, f"Document not found: {name}") from error
        store.update(chat_id)
        return {"documents": remaining}

    # ---------- AI News ----------
    def check_frequency(frequency):
        if frequency not in settings.NEWS_FREQUENCIES:
            raise HTTPException(400, f"Unknown frequency: {frequency}")

    @app.get("/api/news/{frequency}")
    def get_news(frequency: str, entry: str | None = Query(default=None)):
        """A saved summary (the latest one unless `entry` names a date) and the list of saved dates."""
        check_frequency(frequency)
        if entry is not None and not is_entry(entry):
            raise HTTPException(400, "entry must be a date in YYYY-MM-DD form")
        entries = list_entries(services.news_dir, frequency)
        entry = entry or (entries[0] if entries else None)
        path = entry_path(services.news_dir, frequency, entry) if entry else None
        if path is None or not path.exists():
            return {"frequency": frequency, "entry": None, "entries": entries, "markdown": None, "updated_at": None}
        return {
            "frequency": frequency,
            "entry": entry,
            "entries": entries,
            "markdown": read_text_file(path),
            "updated_at": path.stat().st_mtime,
        }

    @app.post("/api/news/runs")
    def start_news(body: StartNews, user: User):
        frequency = body.frequency.lower()
        check_frequency(frequency)
        require_keys(settings.NEWS_USECASE)
        model = pick_model(body.model)
        owner = is_owner(user)
        # Saved news is shared by everyone, so only the owner's runs are saved.
        graph = services.graph(settings.NEWS_USECASE, model, review_news=body.review or not owner)
        require_searches_left(user)
        spend(user, "news")
        if not take_search({"configurable": {"unlimited": owner}}):
            usage.give_back(user["id"], "news")
            raise HTTPException(429, SEARCHES_USED_UP)
        run_id = f"{NEWS_RUN_PREFIX}{uuid.uuid4()}"
        config = {"configurable": {"thread_id": run_id, "unlimited": owner}}
        graph_input = {"messages": [HumanMessage(content=frequency)], "frequency": frequency, "topic": body.topic or ""}

        def events():
            yield "run", {"run_id": run_id}
            paused = False
            try:
                for event, data in run_events(graph, graph_input, config, nodes={"summarize_news"}):
                    if event == "interrupt" and not owner:  # show the draft; there is nothing to save
                        yield "preview", {"summary": data["summary"]}
                        return
                    paused = paused or event == "interrupt"
                    yield event, data
                if not paused:
                    entry = graph.get_state(config).values.get("entry")
                    yield "saved", {"frequency": frequency, "entry": entry}
            finally:
                if not paused:  # finished or failed: its saved state is no longer needed
                    store.checkpointer.delete_thread(run_id)

        return stream(events())

    @app.post("/api/news/runs/{run_id}/resume")
    def resume_news(run_id: str, body: ResumeNews, user: User):
        if body.action not in ("save", "discard"):
            raise HTTPException(400, "action must be 'save' or 'discard'")
        if not is_owner(user):
            raise HTTPException(403, OWNER_SAVES_NEWS)
        require_keys(settings.NEWS_USECASE)
        graph = services.graph(settings.NEWS_USECASE, pick_model(body.model), review_news=True)
        config = {"configurable": {"thread_id": run_id}}
        release = lock_chat(run_id)  # a double-click on Save must not save twice
        try:
            if pending_interrupt(graph, config) is None:
                raise HTTPException(409, "This news run is not waiting for review.")
            try:
                result = graph.invoke(Command(resume=body.model_dump(exclude={"model"})), config)
            finally:
                store.checkpointer.delete_thread(run_id)
        finally:
            release()
        return {"status": result.get("status"), "frequency": result.get("frequency"), "entry": result.get("entry")}

    # ---------- built React app (production) ----------
    dist = settings.FRONTEND_DIST
    if (dist / "index.html").exists():
        app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")

        @app.get("/{path:path}", include_in_schema=False)
        def spa(path: str):
            if path.startswith("api/"):
                raise HTTPException(404)
            candidate = dist / path
            if path and candidate.is_file():
                return FileResponse(candidate)
            return FileResponse(dist / "index.html")

    return app
