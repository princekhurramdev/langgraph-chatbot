"""FastAPI backend for the ChatGPT-style React UI.

Run (dev):  python -m uvicorn src.langgraphagenticai.api.server:create_app --factory --port 8000
"""

import uuid

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from langchain_core.messages import HumanMessage
from langgraph.types import Command
from pydantic import BaseModel, Field

from src.langgraphagenticai.api import settings
from src.langgraphagenticai.api.services import AppServices, default_services
from src.langgraphagenticai.api.store import DEFAULT_TITLE
from src.langgraphagenticai.api.streaming import pending_interrupt, read_thread, history_from_messages, run_events, sse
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
    review: bool = True
    model: str | None = None


class ResumeNews(BaseModel):
    action: str  # "save" | "discard"
    summary: str | None = None
    model: str | None = None


def create_app(services: AppServices | None = None) -> FastAPI:
    services = services or default_services()
    app = FastAPI(title="LangGraph AI Assistant")
    app.state.services = services
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
        allow_methods=["*"],
        allow_headers=["*"],
    )
    store = services.store

    # ---------- helpers ----------
    def get_chat_or_404(chat_id):
        chat = store.get(chat_id)
        if chat is None:
            raise HTTPException(404, "Chat not found")
        return chat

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

    def stream(events):
        def body():
            try:
                for event, data in events:
                    yield sse(event, data)
            except Exception as error:  # surface errors to the UI instead of a broken stream
                yield sse("error", {"message": str(error)})
            yield sse("done", {})

        return StreamingResponse(
            body(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    def make_title(model, content):
        try:
            reply = services.llm_factory(model).invoke(TITLE_PROMPT.format(content=content[:1000]))
            title = message_text(reply).strip().strip('"\'').rstrip(".")
            return title[:80] or None
        except Exception:
            return None

    # ---------- config ----------
    @app.get("/api/config")
    def get_config():
        return {
            "models": services.models,
            "modes": MODE_INFO,
            "upload_types": [f".{ext}" for ext in SUPPORTED_EXTENSIONS],
            "keys": {"openai": bool(services.openai_key()), "tavily": bool(services.tavily_key())},
        }

    # ---------- chats ----------
    @app.get("/api/chats")
    def list_chats():
        return store.list()

    @app.post("/api/chats", status_code=201)
    def create_chat(body: CreateChat):
        if body.mode not in settings.CHAT_MODES:
            raise HTTPException(400, f"Unknown mode: {body.mode}")
        return store.create(body.mode, pick_model(body.model))

    @app.patch("/api/chats/{chat_id}")
    def update_chat(chat_id: str, body: UpdateChat):
        get_chat_or_404(chat_id)
        if body.mode is not None and body.mode not in settings.CHAT_MODES:
            raise HTTPException(400, f"Unknown mode: {body.mode}")
        if body.model is not None:
            pick_model(body.model)
        return store.update(chat_id, **body.model_dump(exclude_none=True))

    @app.delete("/api/chats/{chat_id}", status_code=204)
    def delete_chat(chat_id: str):
        get_chat_or_404(chat_id)
        store.delete(chat_id)
        services.delete_chat_data(chat_id)

    @app.get("/api/chats/{chat_id}/messages")
    def get_messages(chat_id: str):
        chat = get_chat_or_404(chat_id)
        messages, pending = read_thread(store.checkpointer, chat_id)
        return {
            "chat": chat,
            "items": history_from_messages(messages),
            "pending": pending,
            "documents": services.list_documents(chat_id),
        }

    @app.post("/api/chats/{chat_id}/messages")
    def send_message(chat_id: str, body: SendMessage):
        chat = get_chat_or_404(chat_id)
        model = pick_model(body.model or chat["model"])
        graph = chat_graph(chat, model, body.ask_before_search)
        config = {"configurable": {"thread_id": chat_id}}
        if pending_interrupt(graph, config) is not None:
            raise HTTPException(409, "Answer the pending approval first.")

        first_message = chat["title"] == DEFAULT_TITLE
        store.update(chat_id, model=model, **({"title": body.content[:60]} if first_message else {}))

        def events():
            yield from run_events(graph, {"messages": [HumanMessage(content=body.content)]}, config)
            if first_message and services.auto_title:
                title = make_title(model, body.content)
                if title:
                    store.update(chat_id, title=title)
                    yield "title", {"title": title}

        return stream(events())

    @app.post("/api/chats/{chat_id}/resume")
    def resume_chat(chat_id: str, body: ResumeChat):
        chat = get_chat_or_404(chat_id)
        model = pick_model(body.model or chat["model"])
        graph = chat_graph(chat, model, body.ask_before_search)
        config = {"configurable": {"thread_id": chat_id}}
        if pending_interrupt(graph, config) is None:
            raise HTTPException(409, "Nothing is waiting for approval.")
        store.update(chat_id)
        return stream(run_events(graph, Command(resume={"approved": body.approved}), config))

    @app.post("/api/chats/{chat_id}/documents")
    def upload_documents(chat_id: str, files: list[UploadFile] = File(...)):
        chat = get_chat_or_404(chat_id)
        if chat["mode"] != "docs":
            raise HTTPException(400, "Documents can only be added to Docs chats.")
        require_keys("Chat with Docs")
        payload = []
        for upload in files:
            name = upload.filename or "document"
            if not name.lower().endswith(tuple(f".{ext}" for ext in SUPPORTED_EXTENSIONS)):
                raise HTTPException(400, f"Unsupported file type: {name}")
            payload.append((name, upload.file.read()))
        try:
            names, chunks = services.add_documents(chat_id, payload)
        except ValueError as error:
            raise HTTPException(400, str(error)) from error
        store.update(chat_id)
        return {"documents": names, "chunks": chunks}

    # ---------- AI News ----------
    def news_file(frequency):
        return services.news_dir / f"{frequency}_summary.md"

    def check_frequency(frequency):
        if frequency not in settings.NEWS_FREQUENCIES:
            raise HTTPException(400, f"Unknown frequency: {frequency}")

    @app.get("/api/news/{frequency}")
    def get_news(frequency: str):
        check_frequency(frequency)
        path = news_file(frequency)
        if not path.exists():
            return {"frequency": frequency, "markdown": None, "updated_at": None}
        return {"frequency": frequency, "markdown": read_text_file(path), "updated_at": path.stat().st_mtime}

    @app.post("/api/news/runs")
    def start_news(body: StartNews):
        frequency = body.frequency.lower()
        check_frequency(frequency)
        require_keys(settings.NEWS_USECASE)
        model = pick_model(body.model)
        graph = services.graph(settings.NEWS_USECASE, model, review_news=body.review)
        run_id = f"news-{uuid.uuid4()}"
        config = {"configurable": {"thread_id": run_id}}

        def events():
            yield "run", {"run_id": run_id}
            paused = False
            for event, data in run_events(
                graph,
                {"messages": [HumanMessage(content=frequency)], "frequency": frequency},
                config,
                nodes={"summarize_news"},
            ):
                paused = paused or event == "interrupt"
                yield event, data
            if not paused:
                yield "saved", {"frequency": frequency}

        return stream(events())

    @app.post("/api/news/runs/{run_id}/resume")
    def resume_news(run_id: str, body: ResumeNews):
        if body.action not in ("save", "discard"):
            raise HTTPException(400, "action must be 'save' or 'discard'")
        require_keys(settings.NEWS_USECASE)
        graph = services.graph(settings.NEWS_USECASE, pick_model(body.model), review_news=True)
        config = {"configurable": {"thread_id": run_id}}
        if pending_interrupt(graph, config) is None:
            raise HTTPException(409, "This news run is not waiting for review.")
        result = graph.invoke(Command(resume=body.model_dump(exclude={"model"})), config)
        return {"status": result.get("status"), "frequency": result.get("frequency")}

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
