"""FastAPI backend for the ChatGPT-style React UI.

Run (dev):  python -m uvicorn src.langgraphagenticai.api.server:create_app --factory --port 8000
"""

import logging
import os
import time
import uuid

from fastapi import Depends, FastAPI, File, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from langchain_core.messages import HumanMessage
from langgraph.types import Command
from pydantic import BaseModel, Field

from src.langgraphagenticai.api import settings
from src.langgraphagenticai.api.auth import AuthError
from src.langgraphagenticai.api.rate_limit import DAY, HOUR, MINUTE, RateLimited, Rule
from src.langgraphagenticai.api.services import AppServices, default_services
from src.langgraphagenticai.api.store import DEFAULT_TITLE, LOCAL_USER
from src.langgraphagenticai.api.usage import UsageCounter
from src.langgraphagenticai.api.streaming import pending_interrupt, read_thread, history_from_messages, run_events, sse
from src.langgraphagenticai.rag.loader import SUPPORTED_EXTENSIONS
from src.langgraphagenticai.utils import message_text

MODE_INFO = [
    {"id": "chat", "label": "Chat", "description": "Talk with the model"},
    {"id": "web", "label": "Web search", "description": "Searches the web when needed"},
    {"id": "docs", "label": "Docs", "description": "Answers from files you upload"},
]
TITLE_PROMPT = (
    "Write a short title of 3 to 6 words for a conversation that starts with the message below. "
    "Reply with the title only, no quotes and no trailing punctuation.\n\nMessage: {content}"
)


log = logging.getLogger("app")


def configure_logging():
    """One readable log line per event; LOG_LEVEL in .env (default INFO)."""
    if not log.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(message)s", "%Y-%m-%d %H:%M:%S"))
        log.addHandler(handler)
        log.propagate = False
    log.setLevel(os.getenv("LOG_LEVEL", "INFO").upper())


class CreateChat(BaseModel):
    mode: str = "chat"
    model: str | None = None


class UpdateChat(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=120)
    mode: str | None = None
    model: str | None = None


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
    model: str | None = None


def create_app(services: AppServices | None = None) -> FastAPI:
    configure_logging()
    services = services or default_services()
    app = FastAPI(title="LangGraph AI Assistant")

    @app.middleware("http")
    async def log_requests(request: Request, call_next):
        """Give every request an id (X-Request-ID) and log method, path, status and time for /api calls."""
        request_id = request.headers.get("x-request-id") or uuid.uuid4().hex[:12]
        request.state.request_id = request_id
        start = time.perf_counter()
        try:
            response = await call_next(request)
        except Exception:
            log.exception("%s %s failed id=%s", request.method, request.url.path, request_id)
            raise
        response.headers["X-Request-ID"] = request_id
        if request.url.path.startswith("/api/"):
            level = logging.WARNING if response.status_code >= 400 else logging.INFO
            log.log(level, "%s %s %s %.0fms id=%s", request.method, request.url.path,
                    response.status_code, (time.perf_counter() - start) * 1000, request_id)
        return response
    app.state.services = services
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins(),  # CORS_ORIGINS in .env, e.g. the Vercel site's address
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["Retry-After", "X-Request-ID"],
    )
    store = services.store
    limits = services.limits
    auth = services.auth

    # ---------- login ----------
    def current_user(request: Request) -> str:
        """The signed-in user's id; "local" when login is off. 401 without a valid Supabase token."""
        if auth is None:
            return LOCAL_USER
        header = request.headers.get("authorization", "")
        token = header[7:].strip() if header.lower().startswith("bearer ") else ""
        try:
            user = auth.verify(token)
        except AuthError as error:
            raise HTTPException(401, str(error)) from error
        request.state.user_id = user.id
        return user.id

    # ---------- usage limits ----------
    messages_per_minute = Rule("messages-minute", limits.messages_per_minute, MINUTE,
                               "You've sent too many messages. Try again in {wait}.")
    messages_per_day = Rule("messages-day", limits.messages_per_day, DAY,
                            "You've reached today's message limit. Try again in {wait}.")
    uploads_per_hour = Rule("uploads-hour", limits.uploads_per_hour, HOUR,
                            "Too many document uploads. Try again in {wait}.")
    news_runs_per_day = Rule("news-day", limits.news_runs_per_day, DAY,
                             "Today's news fetch limit has been reached. Try again in {wait}.")
    daily_cap = Rule("ai-requests-day", limits.daily_ai_request_cap, DAY,
                     "The app has reached its daily AI usage limit. Try again in {wait}.")

    @app.exception_handler(RateLimited)
    def rate_limited(request: Request, error: RateLimited):
        log.warning("Rate limit %s reached for %s (retry in %ss)", error.rule.name, visitor(request), error.retry_after)
        return JSONResponse(
            status_code=429,
            content={"detail": str(error), "retry_after": error.retry_after},
            headers={"Retry-After": str(error.retry_after)},
        )

    def visitor(request: Request) -> str:
        """Who the limits count against: the signed-in user, else the IP address. Behind a proxy
        (TRUST_PROXY=true) the IP is the last X-Forwarded-For entry, the one the proxy added itself;
        earlier entries can be faked by the visitor."""
        user_id = getattr(request.state, "user_id", None)
        if user_id:
            return f"user:{user_id}"
        if limits.trust_proxy:
            forwarded = [part.strip() for part in request.headers.get("x-forwarded-for", "").split(",") if part.strip()]
            if forwarded:
                return f"ip:{forwarded[-1]}"
        return f"ip:{request.client.host if request.client else 'unknown'}"

    def limit(*checks):
        """Count one paid request; raises RateLimited (HTTP 429) when a limit is reached."""
        if limits.enabled:
            services.limiter.hit([*checks, (daily_cap, "all")])

    # ---------- helpers ----------
    def get_chat_or_404(chat_id, user_id):
        chat = store.get(chat_id)
        if chat is None or chat.get("user_id", LOCAL_USER) != user_id:  # someone else's chat looks missing
            raise HTTPException(404, "Chat not found")
        return chat

    def pick_model(model):
        available = services.available_models()
        if not model or (model not in available and model in services.models):
            return available[0]  # no model chosen, or a configured one this key can't use: use the default
        if model not in available:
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

    def stream(events):
        def body():
            try:
                for event, data in events:
                    yield sse(event, data)
            except Exception as error:  # surface errors to the UI instead of a broken stream
                log.exception("Error while streaming a reply")
                yield sse("error", {"message": str(error)})
            yield sse("done", {})

        return StreamingResponse(
            body(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    def counted(kind, chat_id, model, counter, events, user_id=None):
        """Pass the events through, then save the tokens the run used (even if it was stopped)."""
        try:
            yield from events
        finally:
            if counter.total:
                store.record_usage(kind, chat_id, model, counter.input_tokens, counter.output_tokens, user_id=user_id)

    def run_config(thread_id, counter):
        return {"configurable": {"thread_id": thread_id}, "callbacks": [counter]}

    def make_title(model, content, chat_id=None, user_id=None):
        counter = UsageCounter()
        try:
            reply = services.llm_factory(model).invoke(
                TITLE_PROMPT.format(content=content[:1000]), config={"callbacks": [counter]}
            )
            title = message_text(reply).strip().strip('"\'').rstrip(".")
            return title[:80] or None
        except Exception:
            return None
        finally:
            if counter.total:
                store.record_usage("title", chat_id, model, counter.input_tokens, counter.output_tokens, user_id=user_id)

    # ---------- config ----------
    @app.get("/api/config")
    def get_config():
        return {
            "models": services.available_models(),
            "modes": MODE_INFO,
            "upload_types": [f".{ext}" for ext in SUPPORTED_EXTENSIONS],
            "keys": {"openai": bool(services.openai_key()), "tavily": bool(services.tavily_key())},
            # The React app signs in with these (both are public values, safe to send to the browser).
            "auth": {
                "enabled": auth is not None,
                "supabase_url": auth.url if auth else None,
                "publishable_key": auth.publishable_key if auth else None,
            },
        }

    @app.get("/api/usage")
    def get_usage(user: str = Depends(current_user)):
        """OpenAI tokens used: today, last 7 days, all time, by model and by kind (with login: your own)."""
        return store.usage_summary(user_id=user if auth else None)

    # ---------- chats ----------
    @app.get("/api/chats")
    def list_chats(user: str = Depends(current_user)):
        return store.list(user)

    @app.post("/api/chats", status_code=201)
    def create_chat(body: CreateChat, user: str = Depends(current_user)):
        if body.mode not in settings.CHAT_MODES:
            raise HTTPException(400, f"Unknown mode: {body.mode}")
        return store.create(body.mode, pick_model(body.model), user_id=user)

    @app.patch("/api/chats/{chat_id}")
    def update_chat(chat_id: str, body: UpdateChat, user: str = Depends(current_user)):
        get_chat_or_404(chat_id, user)
        if body.mode is not None and body.mode not in settings.CHAT_MODES:
            raise HTTPException(400, f"Unknown mode: {body.mode}")
        if body.model is not None:
            pick_model(body.model)
        return store.update(chat_id, **body.model_dump(exclude_none=True))

    @app.delete("/api/chats/{chat_id}", status_code=204)
    def delete_chat(chat_id: str, user: str = Depends(current_user)):
        get_chat_or_404(chat_id, user)
        services.delete_chat_data(chat_id)  # documents first (in Postgres they belong to the chat row)
        store.delete(chat_id)

    @app.get("/api/chats/{chat_id}/messages")
    def get_messages(chat_id: str, user: str = Depends(current_user)):
        chat = get_chat_or_404(chat_id, user)
        messages, pending = read_thread(store.checkpointer, chat_id)
        return {
            "chat": chat,
            "items": history_from_messages(messages),
            "pending": pending,
            "documents": services.list_documents(chat_id),
        }

    @app.post("/api/chats/{chat_id}/messages")
    def send_message(chat_id: str, body: SendMessage, request: Request, user: str = Depends(current_user)):
        if len(body.content) > limits.max_message_chars:
            raise HTTPException(400, f"Your message is too long. The limit is {limits.max_message_chars:,} characters.")
        chat = get_chat_or_404(chat_id, user)
        model = pick_model(body.model or chat["model"])
        graph = chat_graph(chat, model, body.ask_before_search)
        counter = UsageCounter()
        config = run_config(chat_id, counter)
        if pending_interrupt(graph, config) is not None:
            raise HTTPException(409, "Answer the pending approval first.")
        who = visitor(request)
        limit((messages_per_minute, who), (messages_per_day, who))

        first_message = chat["title"] == DEFAULT_TITLE
        store.update(chat_id, model=model, **({"title": body.content[:60]} if first_message else {}))

        def events():
            yield from counted(chat["mode"], chat_id, model, counter,
                               run_events(graph, {"messages": [HumanMessage(content=body.content)]}, config),
                               user_id=user)
            if first_message and services.auto_title:
                title = make_title(model, body.content, chat_id, user)
                if title:
                    store.update(chat_id, title=title)
                    yield "title", {"title": title}

        return stream(events())

    @app.post("/api/chats/{chat_id}/resume")
    def resume_chat(chat_id: str, body: ResumeChat, request: Request, user: str = Depends(current_user)):
        chat = get_chat_or_404(chat_id, user)
        model = pick_model(body.model or chat["model"])
        graph = chat_graph(chat, model, body.ask_before_search)
        counter = UsageCounter()
        config = run_config(chat_id, counter)
        if pending_interrupt(graph, config) is None:
            raise HTTPException(409, "Nothing is waiting for approval.")
        who = visitor(request)
        limit((messages_per_minute, who), (messages_per_day, who))
        store.update(chat_id)
        return stream(counted(chat["mode"], chat_id, model, counter,
                              run_events(graph, Command(resume={"approved": body.approved}), config),
                              user_id=user))

    @app.post("/api/chats/{chat_id}/documents")
    def upload_documents(request: Request, chat_id: str, files: list[UploadFile] = File(...),
                         user: str = Depends(current_user)):
        chat = get_chat_or_404(chat_id, user)
        if chat["mode"] != "docs":
            raise HTTPException(400, "Documents can only be added to Docs chats.")
        require_keys("Chat with Docs")
        payload = []
        for upload in files:
            name = upload.filename or "document"
            if not name.lower().endswith(tuple(f".{ext}" for ext in SUPPORTED_EXTENSIONS)):
                raise HTTPException(400, f"Unsupported file type: {name}")
            payload.append((name, upload.file.read()))
        limit((uploads_per_hour, visitor(request)))
        try:
            names, chunks = services.add_documents(chat_id, payload)
        except ValueError as error:
            raise HTTPException(400, str(error)) from error
        store.update(chat_id)
        return {"documents": names, "chunks": chunks}

    @app.delete("/api/chats/{chat_id}/documents/{name}")
    def remove_document(chat_id: str, name: str, user: str = Depends(current_user)):
        get_chat_or_404(chat_id, user)
        try:
            remaining = services.remove_document(chat_id, name)
        except KeyError:
            raise HTTPException(404, f"No document named {name} in this chat.") from None
        store.update(chat_id)
        return {"documents": remaining}

    # ---------- AI News (shared by everyone; reading needs a sign-in when login is on) ----------
    news_store = services.news_store

    def check_frequency(frequency):
        if frequency not in settings.NEWS_FREQUENCIES:
            raise HTTPException(400, f"Unknown frequency: {frequency}")

    @app.get("/api/news/{frequency}")
    def get_news(frequency: str, user: str = Depends(current_user)):
        check_frequency(frequency)
        latest = news_store.latest(frequency)
        if latest is None:
            return {"frequency": frequency, "markdown": None, "updated_at": None, "location": None}
        return {"frequency": frequency, **latest}

    @app.get("/api/news/{frequency}/history")
    def news_history(frequency: str, user: str = Depends(current_user)):
        """Past summaries for one frequency, newest first."""
        check_frequency(frequency)
        return news_store.history(frequency)

    @app.get("/api/news/{frequency}/history/{entry_id}")
    def news_history_entry(frequency: str, entry_id: str, user: str = Depends(current_user)):
        check_frequency(frequency)
        entry = news_store.entry(frequency, entry_id)
        if entry is None:
            raise HTTPException(404, "Summary not found")
        return {"frequency": frequency, **entry}

    @app.post("/api/news/runs")
    def start_news(body: StartNews, user: str = Depends(current_user)):
        frequency = body.frequency.lower()
        check_frequency(frequency)
        require_keys(settings.NEWS_USECASE)
        model = pick_model(body.model)
        graph = services.graph(settings.NEWS_USECASE, model)
        run_id = f"news-{uuid.uuid4()}"
        counter = UsageCounter()
        config = run_config(run_id, counter)

        if not services.start_news_run(frequency):
            raise HTTPException(409, f"A {frequency} news fetch is already in progress.")
        try:
            cooldown = Rule(f"news-cooldown-{frequency}", 1, limits.news_cooldown_seconds,
                            f"The {frequency} news was fetched recently. Try again in {{wait}}.")
            limit((cooldown, "all"), (news_runs_per_day, "all"))
        except RateLimited:
            services.finish_news_run(frequency)
            raise

        def events():
            try:
                yield "run", {"run_id": run_id}
                yield from counted("news", None, model, counter, run_events(
                    graph,
                    {"messages": [HumanMessage(content=frequency)], "frequency": frequency},
                    config,
                    nodes={"summarize_news"},
                ))
                latest = news_store.latest(frequency)
                yield "saved", {"frequency": frequency, "location": latest["location"] if latest else None}
            finally:
                services.finish_news_run(frequency)

        return stream(events())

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
