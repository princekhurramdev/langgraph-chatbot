"""
Answer-quality checks with the REAL models (uses your OpenAI / Tavily credits).

    python -m evals.run_evals                 # all cases, default model
    python -m evals.run_evals --model gpt-5.4-nano --only web

Each case in evals/cases.json lists groups of words; the answer must contain at least one
word from every group (case-insensitive). Web cases must also use the answer layout
(### Details and ### Sources with numbered citations). The unit tests (pytest) check the code;
these checks show whether the prompts still give good answers after you change them.
"""

import argparse
import json
import re
import sys
import time
import uuid
from pathlib import Path

from langchain_core.messages import HumanMessage

from src.langgraphagenticai.api import settings
from src.langgraphagenticai.api.services import default_services
from src.langgraphagenticai.api.usage import UsageCounter
from src.langgraphagenticai.utils import message_text

CASES_FILE = Path(__file__).with_name("cases.json")


def check(case: dict, answer: str) -> list[str]:
    """The problems with an answer (empty list = pass)."""
    problems = []
    lower = answer.lower()
    for group in case.get("must_include", []):
        if not any(word.lower() in lower for word in group):
            problems.append(f"missing one of: {', '.join(group)}")
    if case.get("web_format"):
        if "### Sources" not in answer:
            problems.append("no ### Sources section")
        if not re.search(r"\[\d{1,2}\]\(https?://", answer):
            problems.append("no numbered citation links")
    return problems


def run_case(services, case: dict, model: str, counter: UsageCounter) -> str:
    # A throwaway chat row (in Postgres, documents must belong to a chat); removed afterwards.
    chat_id = services.store.create(case["mode"], model, user_id="eval", title="Eval")["id"]
    try:
        if case["mode"] == "docs":
            services.add_documents(chat_id, [("plan.txt", case["document"].encode())])
        graph = services.graph(settings.CHAT_MODES[case["mode"]], model, ask_before_search=False, chat_id=chat_id)
        config = {"configurable": {"thread_id": chat_id}, "callbacks": [counter]}
        result = graph.invoke({"messages": [HumanMessage(case["question"])]}, config)
        return message_text(result["messages"][-1])
    finally:
        services.delete_chat_data(chat_id)
        services.store.delete(chat_id)  # also clears the checkpoints


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--model", help="OpenAI model (default: the app's default)")
    parser.add_argument("--only", choices=["chat", "web", "docs"], help="run one kind of case")
    args = parser.parse_args(argv)

    services = default_services()
    if not services.openai_key():
        raise SystemExit("OPENAI_API_KEY is not set in .env")
    cases = [c for c in json.loads(CASES_FILE.read_text(encoding="utf-8")) if not args.only or c["mode"] == args.only]
    if any(c["mode"] == "web" for c in cases) and not services.tavily_key():
        raise SystemExit("TAVILY_API_KEY is not set in .env (needed for web cases; or use --only chat)")
    model = args.model or services.available_models()[0]

    counter, failures = UsageCounter(), 0
    print(f"Model: {model}   Cases: {len(cases)}\n")
    for case in cases:
        start = time.perf_counter()
        try:
            problems = check(case, run_case(services, case, model, counter))
        except Exception as error:
            problems = [f"error: {error}"]
        failures += bool(problems)
        status = "PASS" if not problems else "FAIL"
        print(f"{status}  {case['id']:<24} {time.perf_counter() - start:5.1f}s  {'; '.join(problems)}")

    print(f"\n{len(cases) - failures}/{len(cases)} passed · tokens used: {counter.input_tokens:,} in, {counter.output_tokens:,} out")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
