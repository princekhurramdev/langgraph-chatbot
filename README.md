# Agentic AI Chatbot & News Summarizer 

A ChatGPT-style web app (React + FastAPI) powered by LangGraph: chat with OpenAI models, let the assistant search the web with Tavily (with your approval), ask questions about your own documents, and generate AI news summaries you review before saving.

## Features

- **Modern chat UI:** a React interface with a dark theme (purple glow) and a light theme, a sidebar of saved chats (rename, delete), streaming replies, Markdown with highlighted code blocks and copy buttons, Stop, voice dictation, and Markdown export.
- **Chat:** multi-turn conversations. Every chat is saved in SQLite and survives restarts. Only the most recent part of a long chat (about 12k tokens, set by `MAX_HISTORY_TOKENS`) is sent to the model, so long chats stay fast and cheap; the full history stays saved and visible.
- **Custom instructions:** each chat can have its own instructions (the **Instructions** button in the top bar), added to the system prompt in every mode. Plain chat has a default system prompt that includes today's date.
- **Web Search, with approval:** the model decides when to search. With *Ask before searching* on, the LangGraph graph pauses with `interrupt()` and shows the query; you click Approve or Deny. Results appear as source cards.
- **Chat with Docs (RAG):** attach PDF, TXT or Markdown files. Each Docs chat gets its own FAISS index, saved on disk. Search is hybrid: meaning-based FAISS search plus BM25 keyword search (for exact names, codes and numbers), merged with reciprocal rank fusion. Answers cite passages, for example `[report.pdf p.3]`. Remove a single document with the × on its chip.
- **AI News:** fetch daily, weekly or monthly AI news on a topic you choose (blank = the default AI news topic). The summary streams in and is saved by date to `AINews/{frequency}/YYYY-MM-DD.md`; a history picker shows earlier summaries. Each story is a card with a 3–5 sentence summary, a "Read more" link, and the article's own preview picture when the news site provides one.
- **Auto titles:** chats get a short AI-written title after the first reply.
- **Keys stay on the server:** OpenAI and Tavily keys are read from `.env` and never sent to the browser.

## Tech Stack

| Layer | Technology |
| --- | --- |
| Frontend | React 19, TypeScript, Vite, Tailwind CSS v4, Radix UI, TanStack Query, react-markdown + highlight.js, lucide icons |
| Backend | FastAPI, Server-Sent Events streaming, SQLite (`langgraph-checkpoint-sqlite` + a chats table) |
| AI | LangGraph (graphs, tool loops, `interrupt()` / `Command(resume=...)`), LangChain, OpenAI chat + embeddings, Tavily |
| RAG | `pypdf`, `langchain-text-splitters`, FAISS |
| Tests | `pytest` with a scripted fake chat model, FastAPI `TestClient` |

## Architecture

```mermaid
flowchart LR
    UI[React UI<br/>frontend/] -->|REST + SSE /api| API[FastAPI<br/>api/server.py]
    API --> S[AppServices<br/>graph cache, doc indexes]
    S --> GB[GraphBuilder]
    GB --> G[LangGraph graphs]
    G -->|LLM| O[OpenAI]
    G -->|search| T[Tavily]
    G -->|retriever tool| F[(FAISS<br/>data/indexes)]
    G -->|checkpoints| DB[(SQLite<br/>data/app.db)]
    G -->|save_result| N[AINews/*.md]
```

The stream sends these events: `token`, `tool_call`, `tool_result`, `interrupt`, `title`, `error`, `done` (plus `run` and `saved` for news).

## LangGraph Workflows

**Chat:** `START → chatbot → END`

**Web Search (human approval):**

```mermaid
flowchart LR
    S([START]) --> C[chatbot]
    C --> R{tools_condition}
    R -->|tool call| A[approve_search: interrupt]
    A -->|approved| T[tools: Tavily]
    A -->|denied| C
    T --> C
    R -->|no tool call| E([END])
```

**Chat with Docs:** `chatbot ⇄ tools (search_documents)`, with a system prompt that requires citations.

**AI News (human review):**

```mermaid
flowchart LR
    S([START]) --> F[fetch_news] --> N[summarize_news] --> V[review_summary: interrupt]
    V -->|save, with edits| R[save_result] --> E([END])
    V -->|discard| E
```

## Project Structure

```text
agentic-chatbot/
├── run.ps1                         # .\run.ps1 (build + serve) or .\run.ps1 -Dev (hot reload)
├── requirements.txt / .env.example / pytest.ini
├── AINews/                         # Saved news summaries: daily/, weekly/, monthly/ (one file per date)
├── data/                           # SQLite DB + FAISS indexes (created at runtime, gitignored)
├── frontend/                       # React app
│   └── src/
│       ├── App.tsx                 # Layout, routing, chat actions
│       ├── components/             # Sidebar, TopBar, ChatView, Composer, Message,
│       │                           # ToolActivity, ApprovalCard, NewsPage, Markdown, ui
│       ├── hooks/                  # useChat (SSE stream), useTheme, useRoute, usePersistentState
│       └── lib/api.ts              # Typed API client + SSE reader
├── tests/                          # Graph, RAG, news and API tests
└── src/langgraphagenticai/
    ├── api/                        # server.py, services.py, store.py, streaming.py, settings.py, chat_locks.py
    ├── graph/graph_builder.py      # Builds all four workflows
    ├── nodes/                      # chatbot, tool chatbot, approval, AI news nodes,
    │                               # model_input.py (system prompt, instructions, history trimming)
    ├── rag/                        # loader, FAISS index, hybrid (FAISS + BM25) retriever tool
    ├── news_archive.py             # Dated news files and the move from the old single-file layout
    ├── state/state.py              # State and NewsState
    ├── tools/search_tool.py        # Tavily tool
    └── config/app_config.ini       # Model list, embedding model, history token limit
```

## Setup

You need Python 3.11+ (tested on 3.13), Node.js 20+, an OpenAI API key, and a Tavily API key.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
npm --prefix frontend install
Copy-Item .env.example .env   # then put your keys in .env
```

## Running

```powershell
.\run.ps1          # builds the UI and serves everything at http://localhost:8000
.\run.ps1 -Dev     # hot reload: open http://localhost:5173 (API on :8000)
```

Or run it by hand: `python -m uvicorn src.langgraphagenticai.api.server:create_app --factory --port 8000` after `npm --prefix frontend run build`.

Models, the embedding model and `MAX_HISTORY_TOKENS` come from `src/langgraphagenticai/config/app_config.ini`; edit the list if a model isn't available to your account.

## Tests

```powershell
python -m pytest
npm --prefix frontend run build   # TypeScript typecheck + production build
```

The Python suite runs offline, with a fake chat model, a fake Tavily client and fake embeddings. It covers graph routing, approval approve/deny, news review save/discard, news topics and history, RAG citations and hybrid search, document removal, history trimming, custom instructions, the one-run-per-chat lock, bounded caches, chat CRUD, SSE streaming, auto titles, and history surviving a restart.

## Limitations

- Scanned PDFs without a text layer can't be indexed (no OCR).
- Voice dictation uses the browser's speech recognition (Chrome/Edge), which sends audio to the browser vendor's service.
- The app is built for a single user on your own machine: there's no login, and everyone who can reach the server shares the chat list.

## License

No license has been specified yet.
