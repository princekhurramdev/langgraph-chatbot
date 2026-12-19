import re
from concurrent.futures import ThreadPoolExecutor
from html import unescape
from pathlib import Path
from urllib.parse import urljoin

import httpx
from langchain_core.prompts import ChatPromptTemplate
from langgraph.graph import END
from langgraph.types import Command, interrupt

from src.langgraphagenticai.news_archive import entry_path, today_entry
from src.langgraphagenticai.paths import AINEWS_DIR
from src.langgraphagenticai.state.state import NewsState
from src.langgraphagenticai.utils import message_text

DEFAULT_NEWS_TOPIC = "Top Artificial Intelligence (AI) technology news Pakistan and globally"
MAX_TOPIC_LENGTH = 200
TIME_RANGE_MAP = {"daily": "d", "weekly": "w", "monthly": "m", "year": "y"}
DAYS_MAP = {"daily": 1, "weekly": 7, "monthly": 30, "year": 366}
NO_NEWS_SUMMARY = "_No AI news articles were found for this time frame. Try a wider window._"

IMAGE_META = re.compile(
    r"""<meta[^>]+(?:property|name)=["'](?:og:image(?::secure_url|:url)?|twitter:image(?::src)?)["'][^>]*>""",
    re.IGNORECASE,
)
META_CONTENT = re.compile(r"""content=["']([^"']+)["']""", re.IGNORECASE)
IMAGE_TIMEOUT = 6.0
IMAGE_READ_LIMIT = 400_000  # bytes of the page read while looking for the picture tag


def extract_article_image(html: str, base_url: str) -> str:
    """The article's preview picture (og:image / twitter:image) from its HTML, or ""."""
    for tag in IMAGE_META.findall(html):
        match = META_CONTENT.search(tag)
        if match:
            image = urljoin(base_url, unescape(match.group(1).strip()))
            if image.startswith(("http://", "https://")):
                return image
    return ""


def find_article_image(url: str) -> str:
    """Download the start of an article page and return its preview picture URL, or ""."""
    if not url.startswith(("http://", "https://")):
        return ""
    try:
        with httpx.Client(
            follow_redirects=True,
            timeout=IMAGE_TIMEOUT,
            headers={"User-Agent": "Mozilla/5.0 (compatible; AINewsDigest/1.0)"},
        ) as client, client.stream("GET", url) as response:
            if response.status_code >= 400 or "html" not in response.headers.get("content-type", ""):
                return ""
            page = b""
            for chunk in response.iter_bytes():
                page += chunk
                if len(page) > IMAGE_READ_LIMIT or b"</head>" in chunk.lower():
                    break
            return extract_article_image(page.decode("utf-8", errors="ignore"), str(response.url))
    except Exception:  # a missing picture must never break the news run
        return ""


def news_topic(state) -> str:
    """The search topic for this run: the user's topic, or the default one."""
    topic = " ".join((state.get("topic") or "").split())[:MAX_TOPIC_LENGTH]
    return topic or DEFAULT_NEWS_TOPIC


ARTICLE_TEXT_LIMIT = 1500  # characters of each article's page text sent to the LLM

SUMMARY_PROMPT = ChatPromptTemplate.from_messages([
    ("system", """You write an AI news digest in Markdown from the articles below.

Rules:
- Group the stories by publication date (YYYY-MM-DD, IST timezone), latest date first.
- For every story write a short headline, then a summary of 3 to 5 sentences explaining
  what happened, who is involved and why it matters. Use only facts from the article.
- If the article has an image URL, put it on the line right after the headline as
  ![Headline](image URL), copying the URL exactly. If it has none, leave that line out.
- After each summary put the source link on its own line, in the form [Read more · Site name](URL).
- Never turn the headline or the summary into a link.
- Cover every article that reports a news story; do not leave stories out. If the article
  text is short, still write the summary from what it says (at least 3 sentences).
- Only skip pages that are just a list of headlines with no story of their own, and merge
  articles that report the same story into one entry (keep one link).

Use exactly this format:

### YYYY-MM-DD

#### Headline

![Headline](image URL)

Summary of 3 to 5 sentences.

[Read more · Site name](URL)
"""),
    ("user", "Articles:\n{articles}"),
])


class AINewsNode:
    """Fetch -> summarize -> (review) -> save, with all data kept in NewsState."""

    def __init__(self, llm, tavily_client, output_dir=AINEWS_DIR):
        self.llm = llm
        self.tavily = tavily_client
        self.output_dir = Path(output_dir)

    def fetch_news(self, state: NewsState) -> dict:
        """Fetch AI news for the requested frequency (daily/weekly/monthly)."""
        frequency = (state.get("frequency") or state["messages"][-1].content).strip().lower()
        if frequency not in TIME_RANGE_MAP:
            raise ValueError(f"Unknown news frequency: {frequency!r}")

        topic = news_topic(state)
        response = self.tavily.search(
            query=topic,
            topic="news",
            time_range=TIME_RANGE_MAP[frequency],
            include_answer="advanced",
            max_results=20,
            days=DAYS_MAP[frequency],
            include_raw_content="text",  # page text, so each summary can run to several sentences
        )
        results = response.get("results", [])
        # Look up each article's preview picture, several at a time.
        with ThreadPoolExecutor(max_workers=8) as pool:
            images = list(pool.map(lambda item: find_article_image(item.get("url", "")), results))
        news = [{**item, "image": image} for item, image in zip(results, images, strict=True)]
        return {"frequency": frequency, "topic": topic, "news_data": news}

    def summarize_news(self, state: NewsState) -> dict:
        """Summarize the fetched articles into Markdown with the LLM."""
        news_items = state.get("news_data") or []
        if not news_items:
            return {"summary": NO_NEWS_SUMMARY}

        def describe(item: dict) -> str:
            text = (item.get("raw_content") or item.get("content") or "").strip()
            return (
                f"Title: {item.get('title', '')}\n"
                f"Date: {item.get('published_date', '')}\n"
                f"URL: {item.get('url', '')}\n"
                f"Image: {item.get('image') or 'none'}\n"
                f"Text: {text[:ARTICLE_TEXT_LIMIT]}"
            )

        articles_str = "\n\n---\n\n".join(describe(item) for item in news_items)
        response = self.llm.invoke(SUMMARY_PROMPT.format_messages(articles=articles_str))
        return {"summary": message_text(response)}

    def review_summary(self, state: NewsState) -> Command:
        """
        Human-in-the-loop: pause so the user can edit, save, or discard the draft.
        The UI resumes with {"action": "save", "summary": "..."} or {"action": "discard"}.
        """
        decision = interrupt(
            {"type": "news_review", "frequency": state["frequency"], "summary": state["summary"]}
        )
        if isinstance(decision, dict) and decision.get("action") == "save":
            return Command(
                goto="save_result",
                update={"summary": decision.get("summary") or state["summary"]},
            )
        return Command(goto=END, update={"status": "discarded"})

    def save_result(self, state: NewsState) -> dict:
        """Write the summary to AINews/{frequency}/YYYY-MM-DD.md (UTF-8); a later run the same day replaces it."""
        frequency = state["frequency"]
        entry = today_entry()
        path = entry_path(self.output_dir, frequency, entry)
        path.parent.mkdir(parents=True, exist_ok=True)
        topic = news_topic(state)
        topic_line = f"_Topic: {topic}_\n\n" if topic != DEFAULT_NEWS_TOPIC else ""
        path.write_text(
            f"# {frequency.capitalize()} AI News Summary\n\n{topic_line}{state['summary'].strip()}\n",
            encoding="utf-8",
            newline="\n",
        )
        return {"filename": str(path), "entry": entry, "status": "saved"}
