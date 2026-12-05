"""
Fetch and save an AI News summary without opening the app, for scheduled runs.

    python -m src.langgraphagenticai.jobs.fetch_news daily
    python -m src.langgraphagenticai.jobs.fetch_news weekly --model gpt-5.4-nano

Schedule it with Windows Task Scheduler, cron, or a Render Cron Job (see the README).
It uses the same keys (.env) and saves where the app does: the AINews/ folder, or Supabase
when DATABASE_URL is set.
"""

import argparse
import sys
import uuid

from langchain_core.messages import HumanMessage

from src.langgraphagenticai.api import settings
from src.langgraphagenticai.api.services import default_services
from src.langgraphagenticai.api.usage import UsageCounter


def run(frequency: str, model: str | None = None, services=None) -> str:
    """Run the news workflow once and return where the summary was saved."""
    services = services or default_services()
    if not services.openai_key() or not services.tavily_key():
        raise SystemExit("OPENAI_API_KEY and TAVILY_API_KEY must be set in .env")
    model = model or services.available_models()[0]
    if not services.start_news_run(frequency):
        raise SystemExit(f"A {frequency} news fetch is already running.")
    try:
        graph = services.graph(settings.NEWS_USECASE, model)
        counter = UsageCounter()
        config = {"configurable": {"thread_id": f"news-job-{uuid.uuid4()}"}, "callbacks": [counter]}
        result = graph.invoke({"messages": [HumanMessage(content=frequency)], "frequency": frequency}, config)
    finally:
        services.finish_news_run(frequency)
    if counter.total:
        services.store.record_usage("news", None, model, counter.input_tokens, counter.output_tokens)
    return result["filename"]


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Fetch and save an AI News summary.")
    parser.add_argument("frequency", choices=settings.NEWS_FREQUENCIES)
    parser.add_argument("--model", help="OpenAI model (default: the first one in uiconfigfile.ini)")
    args = parser.parse_args(argv)
    path = run(args.frequency, args.model)
    print(f"Saved {args.frequency} summary to {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
