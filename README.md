# Agentic AI Chatbot & News Summarizer

A ChatGPT-style web app (React + FastAPI) powered by LangGraph: chat with OpenAI models, let the assistant search the web with Tavily (with your approval), ask questions about your own documents, and generate AI news summaries you review before saving.

## Screenshots

**Login page**

![Login page in light mode](docs/screenshots/login-light.webp)

| Chat (dark) | Chat (light) |
| --- | --- |
| ![Chat start page in dark mode](docs/screenshots/chat-dark.webp) | ![Chat start page in light mode](docs/screenshots/chat-light.png) |

**AI News**

![AI News page with a daily summary](docs/screenshots/ai-news-dark.webp)

## Features

- **Login and local accounts:** a sign-in page opens before the app, in the same dark and light themes. Accounts are stored only on your computer: passwords are hashed with scrypt, and sign-in uses an HttpOnly cookie. *Remember me* keeps you signed in for 30 days; otherwise you are signed out when the browser closes. Each account sees only its own chats (AI News is shared). The first account you create takes over the chats made before accounts existed. After 5 wrong passwords a name is locked for a minute. Forgot your password? Run `.\run.ps1 -ResetPassword`.
- **Modern chat UI:** a React interface with a dark theme (purple glow) and a light theme, a sidebar of saved chats (rename, delete), streaming replies, Markdown with highlighted code blocks and copy buttons, Stop (the text written so far is kept), voice dictation, and Markdown export. A reply keeps going in the background if you switch to another chat.
- **Chat:** multi-turn conversations. Every chat is saved in SQLite and survives restarts. Only the most recent part of a long chat (about 12k tokens, set by `MAX_HISTORY_TOKENS`) is sent to the model, so long chats stay fast and cheap; the full history stays saved and visible.
- **Custom instructions:** each chat can have its own instructions (the **Instructions** button in the top bar), added to the system prompt in every mode. Plain chat has a default system prompt that includes today's date.
- **Web Search, with approval:** the model decides when to search. With *Ask before searching* on, the LangGraph graph pauses with `interrupt()` and shows the query; you click Approve or Deny. Results appear as source cards.
- **Chat with Docs (RAG):** attach PDF, TXT or Markdown files. Each Docs chat gets its own FAISS index, saved on disk as plain JSON plus the vectors (no pickle). Files up to 25 MB, 20 per upload; uploading a file again replaces the old copy. Search is hybrid: meaning-based FAISS search plus BM25 keyword search (for exact names, codes and numbers), merged with reciprocal rank fusion. Answers cite passages, for example `[report.pdf p.3]`. Remove a single document with the × on its chip.
- **AI News:** fetch daily, weekly or monthly AI news on a topic you choose (blank = the default AI news topic). The summary streams in and is saved by date to `AINews/{frequency}/YYYY-MM-DD.md`; a history picker shows earlier summaries. Each story is a card with a 3–5 sentence summary, a "Read more" link, and the article's own preview picture when the news site provides one.
- **Auto titles:** chats get a short title from the cheapest model (`TITLE_MODEL`), written alongside the first reply so it never slows it down.
- **Token usage:** the top bar shows the tokens each chat has used, and an estimated cost if you add your prices (`MODEL_PRICES`) to `app_config.ini`.
- **Backups:** `.\run.ps1 -Backup` copies your chats and document indexes to `backups/` (the last 10 are kept).
- **Keys stay on the server:** OpenAI and Tavily keys are read from `.env` and never sent to the browser.

## Tech Stack

| Layer | Technology |
| --- | --- |
| Frontend | React 19, TypeScript, Vite, Tailwind CSS v4, Radix UI, TanStack Query, react-markdown + highlight.js (via lowlight), lucide icons |
| Backend | FastAPI, Server-Sent Events streaming, SQLite (`langgraph-checkpoint-sqlite` + chats, users and sessions tables), scrypt password hashing (Python standard library) |
| AI | LangGraph (graphs, tool loops, `interrupt()` / `Command(resume=...)`), LangChain, OpenAI chat + embeddings, Tavily |
| RAG | `pypdf`, `langchain-text-splitters`, FAISS |
| Tests | `pytest` with a scripted fake chat model, FastAPI `TestClient`; Vitest for the frontend; `ruff` and `oxlint`; GitHub Actions CI |

## Architecture

```mermaid
flowchart LR
    UI[React UI<br/>frontend/] -->|REST + SSE /api<br/>session cookie| API[FastAPI<br/>api/server.py]
    API -->|sign-in, sessions| AU[(Accounts<br/>data/app.db)]
    API --> S[AppServices<br/>graph cache, doc indexes]
    S --> GB[GraphBuilder]
    GB --> G[LangGraph graphs]
    G -->|LLM| O[OpenAI]
    G -->|search| T[Tavily]
    G -->|retriever tool| F[(FAISS<br/>data/indexes)]
    G -->|checkpoints| DB[(SQLite<br/>data/app.db)]
    G -->|save_result| N[AINews/*.md]
```

The stream sends these events: `token`, `tool_call`, `tool_result`, `interrupt`, `usage`, `title`, `error`, `done` (plus `run` and `saved` for news).

Every `/api` route except `/api/auth/*` (`status`, `register`, `login`, `logout`, `me`) needs a signed-in session; without one the server answers 401 and the UI goes back to the login page.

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
├── run.ps1                         # .\run.ps1 (build + serve), -Dev (hot reload), -Backup, -ResetPassword
├── requirements.txt                # what the app needs; requirements-dev.txt adds pytest + ruff
├── .env.example / pytest.ini / ruff.toml / LICENSE
├── .github/workflows/ci.yml        # lint + tests + build on every push
├── AINews/                         # Saved news summaries: daily/, weekly/, monthly/ (one file per date)
├── data/                           # SQLite DB (chats, accounts, sessions) + FAISS indexes (gitignored)
├── backups/                        # made by .\run.ps1 -Backup (gitignored)
├── frontend/                       # React app
│   └── src/
│       ├── App.tsx                 # Layout, routing, chat actions
│       ├── components/             # AuthGate + LoginPage, Sidebar, TopBar, ChatView, Composer,
│       │                           # Message, ToolActivity, ApprovalCard, NewsPage, Markdown, ui
│       ├── hooks/                  # useChat (SSE stream), useTheme, useRoute, usePersistentState
│       └── lib/                    # api.ts (typed API client + SSE reader), highlight.ts (code colors)
├── tests/                          # Graph, RAG, news, API and sign-in tests
└── src/langgraphagenticai/
    ├── api/                        # server.py, auth.py (accounts, sessions), services.py, store.py,
    │                               # streaming.py, settings.py, chat_locks.py
    ├── graph/graph_builder.py      # Builds all four workflows
    ├── nodes/                      # chatbot, tool chatbot, approval, AI news nodes,
    │                               # model_input.py (system prompt, instructions, history trimming)
    ├── rag/                        # loader, vector_store.py (FAISS), hybrid (FAISS + BM25) retriever tool
    ├── news_archive.py             # Dated news files and the move from the old single-file layout
    ├── backup.py                   # Copies data/ to backups/<date-time>/
    ├── reset_password.py           # Sets a new password for a forgotten account
    ├── state/state.py              # State and NewsState
    ├── tools/search_tool.py        # Tavily tool
    └── config/app_config.ini       # Models, title model, prices, embedding model, history token limit
```

## Setup

You need Python 3.11+ (tested on 3.13), Node.js 20+, an OpenAI API key, and a Tavily API key.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements-dev.txt   # or requirements.txt if you won't run the tests
npm --prefix frontend install
Copy-Item .env.example .env   # then put your keys in .env
```

## Running

```powershell
.\run.ps1          # builds the UI and serves everything at http://localhost:8000
.\run.ps1 -Dev     # hot reload: open http://localhost:5173 (API on :8000)
```

The first time you open the app it asks you to create an account; your existing chats move into it. After that, sign in with your username or email. More accounts can be made from the login page with **Create one**, each with its own chats.

Forgot a password? There is no reset email, because accounts exist only on this computer. Run this in the project folder; it asks for the username and a new password, and signs that account out everywhere:

```powershell
.\run.ps1 -ResetPassword
```

The server only listens on `127.0.0.1` and only answers to the host names `localhost` and `127.0.0.1`, so other computers, and web pages that try to reach it through their own domain, are refused. Don't start it with `--host 0.0.0.0`: anyone on your network could then read your chats and use your API keys. Keys changed in `.env` apply without a restart. To keep your data somewhere other than `data/`, set `APP_DATA_DIR` in `.env` (see `.env.example`).

To back up: `.\run.ps1 -Backup`. To restore, stop the server and copy a backup's `app.db` and `indexes/` back into `data/`.

Or run it by hand: `python -m uvicorn src.langgraphagenticai.api.server:create_app --factory --port 8000` after `npm --prefix frontend run build`.

Models, the title model, optional prices, the embedding model and `MAX_HISTORY_TOKENS` come from `src/langgraphagenticai/config/app_config.ini`; edit the list if a model isn't available to your account.

## Daily limits

For a server that other people use, each account has daily limits, so one person can't run up your OpenAI and Tavily bills. Change them in `app_config.ini` (`0` = no limit) and restart the app.

| Per member, per day | Default | Everyone together, per day | Default |
|---|---|---|---|
| Chat questions | 20 | Web searches (chat and news) | 30 |
| Web search questions | 10 | New accounts | 5 |
| Document questions | 10 | | |
| Uploaded files (max 5 MB and 100 pages each) | 3 | | |
| AI News runs | 7 | | |

Messages can be up to 4,000 characters. Counting starts again at midnight, UTC+5.

The **owner** (the first account created, or `OWNER_USERNAME` in `.env`) has no limits and is the only one who can save AI News; other members get a preview that only they see. The limits are not a billing cap: also set a spending limit with your API providers.

## Tests

```powershell
python -m pytest                  # backend tests
python -m ruff check .            # Python lint
npm --prefix frontend test        # frontend tests (Vitest)
npm --prefix frontend run lint    # frontend lint (oxlint)
npm --prefix frontend run build   # TypeScript strict typecheck + production build
```

GitHub Actions runs all of these on every push (`.github/workflows/ci.yml`).

The Python suite runs offline, with a fake chat model, a fake Tavily client and fake embeddings. It covers graph routing, approval approve/deny, news review save/discard, news topics and history, RAG citations and hybrid search, document removal, history trimming, custom instructions, the one-run-per-chat lock, bounded caches, chat CRUD, SSE streaming, auto titles, token usage, sign-up and login, per-account chats, the login lockout, password reset, stopped replies being kept, tool calls cut off by Stop, upload limits, daily limits, re-uploads, the host-name check, backups, the vector store (including converting old indexes), and history surviving a restart.

## Limitations

- Scanned PDFs without a text layer can't be indexed (no OCR).
- Voice dictation uses the browser's speech recognition (Chrome/Edge), which sends audio to the browser vendor's service (the mic button's tooltip says so too).
- Accounts keep chats apart on one computer; they don't make it a public server. It still listens only on `127.0.0.1` without HTTPS, so don't expose it to a network or the internet.
- Password reset is a command run on the computer itself; there is no email reset.
- Token counts cover chat replies; auto-titles and AI News runs aren't counted.

## License

MIT, see [LICENSE](LICENSE).
