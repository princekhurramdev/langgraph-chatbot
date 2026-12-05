import json

from evals.run_evals import CASES_FILE, check


def test_cases_file_is_valid():
    cases = json.loads(CASES_FILE.read_text(encoding="utf-8"))
    assert len({case["id"] for case in cases}) == len(cases)
    for case in cases:
        assert case["mode"] in ("chat", "web", "docs") and case["question"]
        assert all(isinstance(group, list) and group for group in case["must_include"])
        assert case["mode"] != "docs" or case["document"]


def test_check_finds_missing_words_and_web_layout():
    case = {"must_include": [["Islamabad"], ["capital", "city"]], "web_format": True}
    good = "Islamabad is the capital [1](https://example.com).\n\n### Sources\n1. [Page](https://example.com)"
    assert check(case, good) == []
    assert check(case, "It is Lahore.") == [
        "missing one of: Islamabad",
        "missing one of: capital, city",
        "no ### Sources section",
        "no numbered citation links",
    ]
