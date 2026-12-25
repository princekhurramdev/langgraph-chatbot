import re
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from email.utils import parsedate_to_datetime
from html import unescape
from pathlib import Path
from urllib.parse import urljoin, urlparse

import httpx
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.runnables import RunnableConfig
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
MIN_STORIES = 8  # a digest shows at least this many stories, when the search finds that many
CANDIDATES_WANTED = 12  # search further if there are fewer articles than this (some get merged or skipped)
MAX_ARTICLES = 15
NEWS_SITES = [
    "techcrunch.com", "theverge.com", "venturebeat.com", "arstechnica.com", "wired.com", "technologyreview.com",
    "artificialintelligence-news.com", "the-decoder.com", "siliconangle.com", "zdnet.com", "engadget.com",
    "reuters.com", "apnews.com", "bbc.com", "cnbc.com", "theguardian.com", "aljazeera.com",
    "dawn.com", "tribune.com.pk", "thenews.com.pk", "brecorder.com", "propakistani.pk", "techjuice.pk",
]
SOCIAL_SITES = [
    "facebook.com", "instagram.com", "x.com", "twitter.com", "youtube.com", "tiktok.com", "linkedin.com",
    "reddit.com", "pinterest.com",
]
LIST_PAGE_PARTS = {"category", "categories", "tag", "tags", "topic", "topics", "hub", "page"}
# used for the default topic only, to leave out stories that merely turned up beside AI news
ABOUT_AI = re.compile(r"\b(AI|A\.I\.|(?i:artificial intelligence|machine learning|chatbots?|OpenAI|Anthropic|DeepMind))\b")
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
- Write at least 8 stories when there are 8 or more articles.

Use exactly this format:

### YYYY-MM-DD

#### Headline

![Headline](image URL)

Summary of 3 to 5 sentences.

[Read more · Site name](URL)
"""),
    ("user", "Articles:\n{articles}"),
])


def is_article(url: str) -> bool:
    """False for home, section, tag and listing pages, which carry headlines but no single story."""
    parts = [part for part in urlparse(url).path.lower().split("/") if part]
    if not parts or LIST_PAGE_PARTS & set(parts[:-1]):
        return False
    # an article's address has a headline-like part ("a-new-model-launches") or says it is an article
    return "articles" in parts or any(len(re.split(r"[-_]", part)) >= 4 for part in parts)


def publication_date(item: dict) -> str:
    value = item.get("published_date") or ""
    try:
        return parsedate_to_datetime(value).date().isoformat()
    except (TypeError, ValueError):
        return value[:10] if re.match(r"\d{4}-\d{2}-\d{2}", value) else date.today().isoformat()


def plain_story(item: dict) -> str:
    """A story written without the model, from the search result itself."""
    title = " ".join((item.get("title") or "Untitled").split())
    text = " ".join((item.get("content") or item.get("raw_content") or "").split())
    text = re.sub(r"[#*\[\]!<>]", "", text)
    if len(text) > 400:
        text = text[:400].rsplit(" ", 1)[0] + "…"
    url = item.get("url", "")
    lines = [f"### {publication_date(item)}", f"#### {title}"]
    if item.get("image"):
        lines.append(f"![{title.replace(']', '')}]({item['image']})")
    lines += [text, f"[Read more · {urlparse(url).netloc.removeprefix('www.')}]({url})"]
    return "\n\n".join(lines)


def count_stories(summary: str) -> int:
    return len(re.findall(r"^#### ", summary, re.MULTILINE))


def group_by_date(*digests: str) -> str:
    """Join digests so that each date heading appears once, latest first."""
    intro, days = [], {}
    for digest in digests:
        head, *sections = re.split(r"^### ", digest, flags=re.MULTILINE)
        if head.strip():
            intro.append(head.strip())
        for section in sections:
            day, _, body = section.partition("\n")
            days.setdefault(day.strip(), []).append(body.strip())
    dated = [f"### {day}\n\n" + "\n\n".join(days[day]) for day in sorted(days, reverse=True)]
    return "\n\n".join(intro + dated)


class AINewsNode:
    """Fetch -> summarize -> (review) -> save, with all data kept in NewsState."""

    def __init__(self, llm, tavily_client, output_dir=AINEWS_DIR, take_search=None):
        self.llm = llm
        self.tavily = tavily_client
        self.output_dir = Path(output_dir)
        self.take_search = take_search  # None = searches are not limited

    def _search(self, topic: str, frequency: str, **options) -> list[dict]:
        response = self.tavily.search(
            query=topic,
            topic="news",
            search_depth="basic",
            time_range=TIME_RANGE_MAP[frequency],
            days=DAYS_MAP[frequency],
            max_results=20,
            include_raw_content="text",  # page text, so each summary can run to several sentences
            **options,
        )
        return response.get("results", [])

    def find_articles(self, topic: str, frequency: str, config: RunnableConfig) -> list[dict]:
        """Trusted news sites first; if that finds too few, look further. Each search costs 1 credit."""
        attempts = [
            (frequency, {"include_domains": NEWS_SITES}),
            # a day can be thin, so the daily digest then takes the rest from the past week
            ("weekly" if frequency == "daily" else frequency, {"include_domains": NEWS_SITES}),
            ("weekly" if frequency == "daily" else frequency, {"exclude_domains": SOCIAL_SITES}),
        ]
        if frequency != "daily":
            del attempts[1]  # it would repeat the first search
        found: dict[str, dict] = {}
        for number, (window, options) in enumerate(attempts):
            if len(found) >= CANDIDATES_WANTED:
                break
            # the run's first search was counted when it started
            if number and self.take_search and not self.take_search(config):
                break
            for item in self._search(topic, window, **options):
                headline = f"{item.get('title', '')} {item.get('content', '')}"
                if topic == DEFAULT_NEWS_TOPIC and not ABOUT_AI.search(headline):
                    continue
                if is_article(item.get("url", "")):
                    found.setdefault(item["url"], item)
        return list(found.values())[:MAX_ARTICLES]

    def fetch_news(self, state: NewsState, config: RunnableConfig) -> dict:
        """Fetch AI news for the requested frequency (daily/weekly/monthly)."""
        frequency = (state.get("frequency") or state["messages"][-1].content).strip().lower()
        if frequency not in TIME_RANGE_MAP:
            raise ValueError(f"Unknown news frequency: {frequency!r}")

        topic = news_topic(state)
        results = self.find_articles(topic, frequency, config)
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

        def write(items):
            articles_str = "\n\n---\n\n".join(describe(item) for item in items)
            return message_text(self.llm.invoke(SUMMARY_PROMPT.format_messages(articles=articles_str)))

        summary = write(news_items)
        if len(news_items) < MIN_STORIES or count_stories(summary) >= MIN_STORIES:
            return {"summary": summary}

        # The model skipped or merged too many: ask for the rest, then fill any gap without it.
        def unused(text):
            return [item for item in news_items if item.get("url", "") not in text]

        extra = write(unused(summary)[: MIN_STORIES - count_stories(summary)])
        if count_stories(extra):
            summary = group_by_date(summary, extra)
        missing = MIN_STORIES - count_stories(summary)
        if missing > 0:
            summary = group_by_date(summary, *(plain_story(item) for item in unused(summary)[:missing]))
        return {"summary": summary}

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
