---
title: LangGraph AI Assistant
emoji: 🔮
colorFrom: purple
colorTo: indigo
sdk: docker
app_port: 8000
pinned: false
short_description: Chat, web search, docs Q&A and AI news with LangGraph
---

# Agentic AI Chatbot & News Summarizer

A ChatGPT-style web app (React + FastAPI) powered by LangGraph: chat with OpenAI models, let the assistant search the web with Tavily (with your approval), ask questions about your own documents, and generate illustrated AI news digests that are saved automatically.

## Features

- **Modern chat UI:** a React interface with a dark theme (purple glow) and a light theme, a sidebar of saved chats (rename, delete), streaming replies, Markdown with highlighted code blocks and copy buttons, Stop, voice dictation, and Markdown export.
- **Chat:** multi-turn conversations. Every chat is saved in SQLite and survives restarts.
- **Web Search, with approval:** the model decides when to search. With *Ask before searching* on, the LangGraph graph pauses with `interrupt()` and shows the query; you click Approve or Deny. One approval covers follow-up searches for the same question (up to 4 searches). Answers have a fixed layout (answer, Details, numbered Sources) with citation chips.
- **Chat with Docs (RAG):** attach PDF, Word (.docx), TXT or Markdown files. Each Docs chat gets its own FAISS index, saved on disk. Remove a file with the × on its chip; uploading a file with the same name replaces it. Passages are picked with MMR (relevant and not repetitive), and answers cite them, for example `[report.pdf p.3]`.
- **AI News:** fetch daily, weekly or monthly AI news. The summary streams in and is saved to `AINews/`. Each story is a card with a 3–5 sentence summary, a "Read more" link, and the article's own preview picture when the news site provides one. The last 30 summaries of each frequency are kept and can be reopened from **Past summaries**. A script can fetch news on a schedule (see [Scheduled news](#scheduled-news)).
- **Usage page:** OpenAI tokens used today, in the last 7 days and in total, by feature and by model.
- **Prompt-injection guard:** the prompts tell the model that web pages, news articles and uploaded files are untrusted data whose instructions must never be followed.
- **Auto titles:** chats get a short AI-written title after the first reply.
- **Keys stay on the server:** OpenAI and Tavily keys are read from `.env` and never sent to the browser.
- **Usage limits:** limits on messages, uploads and news fetches protect your OpenAI and Tavily credits (see [Usage limits](#usage-limits)).
- **Model check:** models in `uiconfigfile.ini` that your OpenAI key can't use are hidden (checked once an hour).
- **Logging:** each API request is logged with its status, time and a request ID (`X-Request-ID` header); errors are logged with their full trace. Set `LOG_LEVEL` in `.env`.

## Tech Stack

| Layer | Technology |
| --- | --- |
| Frontend | React 19, TypeScript, Vite, Tailwind CSS v4, Radix UI, TanStack Query, react-markdown + highlight.js, lucide icons |
| Backend | FastAPI, Server-Sent Events streaming, SQLite (`langgraph-checkpoint-sqlite` + chats and usage tables) |
| AI | LangGraph (graphs, tool loops, `interrupt()` / `Command(resume=...)`), LangChain, OpenAI chat + embeddings, Tavily |
| RAG | `pypdf`, `python-docx`, `langchain-text-splitters`, FAISS (MMR search) |
| Tests | `pytest` with a scripted fake chat model, FastAPI `TestClient`; Vitest for the frontend; answer-quality evals with the real models |
| DevOps | GitHub Actions CI, Dockerfile |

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

**AI News:**

```mermaid
flowchart LR
    S([START]) --> F[fetch_news: Tavily + article pictures] --> N[summarize_news] --> R[save_result] --> E([END])
```

## Project Structure

```text
agentic-chatbot/
├── run.ps1                         # .\run.ps1 (build + serve) or .\run.ps1 -Dev (hot reload)
├── requirements.txt / .env.example / pytest.ini
├── Dockerfile / .dockerignore      # One image: built React app + FastAPI
├── .github/workflows/ci.yml        # Tests + build on every push
├── AINews/                         # Saved news summaries (+ history/ with past ones)
├── evals/                          # Answer-quality checks with the real models
├── data/                           # SQLite DB + FAISS indexes (created at runtime, gitignored)
├── frontend/                       # React app
│   └── src/
│       ├── App.tsx                 # Layout, routing, chat actions
│       ├── components/             # Sidebar, TopBar, ChatView, Composer, Message,
│       │                           # ToolActivity, ApprovalCard, NewsPage, NewsDigest, UsagePage, Markdown, ui
│       ├── hooks/                  # useChat (SSE stream), useTheme, useRoute, usePersistentState
│       └── lib/                    # api.ts (typed API client + SSE reader), digest.ts, utils.ts (+ *.test.ts)
├── tests/                          # Graph, RAG, news and API tests
└── src/langgraphagenticai/
    ├── api/                        # server.py, services.py, store.py, streaming.py, settings.py, rate_limit.py, usage.py
    ├── jobs/fetch_news.py          # Fetch news from the command line (for schedules)
    ├── graph/graph_builder.py      # Builds all four workflows
    ├── nodes/                      # chatbot, tool chatbot, approval, AI news nodes
    ├── rag/                        # loader, FAISS index, retriever tool
    ├── state/state.py              # State and NewsState
    ├── tools/search_tool.py        # Tavily tool
    └── ui/uiconfigfile.ini         # Model list, embedding model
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

Models come from `src/langgraphagenticai/ui/uiconfigfile.ini`. The first one is the default; models your OpenAI key can't use are hidden automatically.

### With Docker

```powershell
docker build -t langgraph-assistant .
docker run -p 8000:8000 --env-file .env langgraph-assistant
```

## Supabase: database storage and login (optional)

Without Supabase settings the app keeps everything on your computer: chats in `data/app.db` (SQLite), document indexes in `data/indexes/` (FAISS), news in `AINews/`, and there's no login. With them:

| What | Where it goes |
| --- | --- |
| Chats, conversation history (LangGraph checkpoints), token usage | Postgres tables `chats`, `usage`, `checkpoint*` |
| Document chunks and embeddings | `doc_files`, `doc_chunks` (pgvector) |
| Original uploaded files | private Storage bucket `documents` |
| AI News summaries and history | `news_summaries` |
| Accounts | Supabase Auth (email + password); each user sees only their own chats |

1. Create a Supabase project and run `supabase/migrations/0001_app_schema.sql` in its SQL editor (it turns on pgvector, creates the tables with row-level security, and the private bucket). The server creates the checkpoint tables itself on first start.
2. In `.env` set `DATABASE_URL` (Connect → **Session pooler** string, with your database password), `SUPABASE_URL`, `SUPABASE_PUBLISHABLE_KEY` and `SUPABASE_SERVICE_KEY` (Project Settings → API Keys). Keep the service key secret: it stays on the server.
3. Start the app. The log says `Storage: Supabase Postgres + Storage` and `Login: Supabase Auth`; the browser shows a sign-in screen where you can create an account.
4. In Supabase → Authentication → URL Configuration, set the *Site URL* to your app's address so confirmation emails link back to it.

`DATABASE_URL` alone moves storage to Postgres without login; `AUTH_REQUIRED=false` keeps login off. With login on, usage limits count per signed-in user instead of per IP, and the Usage page shows your own tokens plus shared AI News runs.

### Hosting the frontend separately (Vercel) and the API on Render

- **Render (API):** build `pip install -r requirements.txt`, start `uvicorn src.langgraphagenticai.api.server:create_app --factory --host 0.0.0.0 --port $PORT`. Add the `.env` values in the Environment tab, plus `TRUST_PROXY=true` and `CORS_ORIGINS=https://your-site.vercel.app`.
- **Vercel (React app):** root directory `frontend`, build `npm run build`, output `dist`, and the environment variable `VITE_API_URL=https://your-api.onrender.com`.
- Or skip Vercel: the Dockerfile builds the React app into the same server, so one Render service serves both.

### Hugging Face Spaces (free, no card)

The YAML header at the top of this README configures a Docker Space: the Dockerfile builds the React app and the API into one image, served on port 8000. In the Space's **Settings → Variables and secrets**, add `OPENAI_API_KEY`, `TAVILY_API_KEY`, `DATABASE_URL` and `SUPABASE_SERVICE_KEY` as *secrets*, and `SUPABASE_URL`, `SUPABASE_PUBLISHABLE_KEY` and `TRUST_PROXY=true` as *variables*. Open the app at its direct address (`https://<user>-<space>.hf.space`) rather than inside the huggingface.co page, so sign-in can keep its session.

## Scheduled news

Fetch a summary without opening the app (it uses the same `.env` keys, and saves to `AINews/` or to Supabase when `DATABASE_URL` is set):

```powershell
.\.venv\Scripts\python.exe -m src.langgraphagenticai.jobs.fetch_news daily
```

- **Windows:** in Task Scheduler, create a daily task whose action runs the command above with *Start in* set to the project folder.
- **Render:** add a *Cron Job* with the command `python -m src.langgraphagenticai.jobs.fetch_news daily` and a schedule such as `0 3 * * *`. Set `DATABASE_URL` on the cron job too, so its summaries land in Supabase where the web app reads them.

## Usage limits

Only requests that cost money are limited. Reading chats and saved news is never limited. When a limit is reached, the server answers `429 Too Many Requests` with a `Retry-After` header and a message such as *"You've sent too many messages. Try again in 1 minute."*

| Limit | Default | Counted |
| --- | --- | --- |
| Chat messages and search approvals | 20 per minute, 200 per day | per signed-in user (per visitor IP without login) |
| Document uploads | 10 per hour | per signed-in user (per visitor IP without login) |
| AI News fetch | 1 every 5 minutes for each frequency, 20 per day | for everyone together |
| All paid requests | 500 per day | for everyone together |
| Message length | 8,000 characters | per message |

Only one fetch per news frequency runs at a time. Change any number in `.env` (see `.env.example`); `0` turns one limit off and `RATE_LIMIT_ENABLED=false` turns them all off. When deployed behind a proxy such as Render, set `TRUST_PROXY=true` so the visitor's real IP is read from `X-Forwarded-For`.

The counts are kept in the server's memory (`api/rate_limit.py`), so they reset when the server restarts and are not shared between several server processes.

## Tests

```powershell
python -m pytest
npm --prefix frontend test        # Vitest: news digest parser and helpers
npm --prefix frontend run build   # TypeScript typecheck + production build
```

The Python suite runs offline, with a fake chat model, a fake Tavily client and fake embeddings. It covers graph routing, approval approve/deny (and one approval per question), news saving and history, the scheduled news job, usage limits, token usage tracking, the model check, blocking of private addresses in the news picture lookup, RAG citations, Word files, removing documents, chat CRUD, SSE streaming, auto titles, history surviving a restart, and login (invalid tokens rejected, each user sees only their own chats). The Postgres/Supabase classes are checked by hand against a real project (see Supabase above). GitHub Actions runs all of these on every push.

**Answer quality (uses your API credits):** `python -m evals.run_evals` asks the real models the questions in `evals/cases.json` and checks each answer for expected facts, citations and the web answer layout. Run it after changing a prompt. Use `--only chat` to skip web searches.

## Limitations

- Scanned PDFs without a text layer can't be indexed (no OCR). Old Word `.doc` files aren't supported; save them as `.docx`.
- News pictures are looked up only on public internet addresses; links that point to localhost or a private network are skipped.
- Voice dictation uses the browser's speech recognition (Chrome/Edge), which sends audio to the browser vendor's service. In other browsers the microphone button is greyed out with a note.
- The Usage page counts OpenAI chat tokens only, not embeddings or Tavily searches.
- Without Supabase there's no login: everyone who can reach the server shares the chat list.
- Sign-in is email + password only (no Google/GitHub sign-in or password reset screen yet).

## Future work

- **More sign-in options:** Google/GitHub sign-in and a password-reset screen.
- **Faster document search at scale:** an HNSW index on `doc_chunks.embedding`.
- **Several server processes:** today the graph cache, usage limits and the news lock live in one process's memory; with several processes they would move to the database or Redis.
- **OCR** for scanned PDFs (for example Tesseract), and hybrid keyword + vector search for documents.
- **Monitoring:** error tracking (Sentry) and LangGraph run traces (LangSmith).
- **End-to-end browser tests** (Playwright) for the main flows.

## License

No license has been specified yet.
