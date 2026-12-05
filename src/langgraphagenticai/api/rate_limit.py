"""
A small in-memory rate limiter (sliding window), so visitors can't use up the
OpenAI and Tavily credits.

Each Rule says "at most `limit` requests per `window` seconds". A request is
checked against several rules at once and is only counted when all of them allow
it, so a blocked request never uses up anyone's allowance.

The counts live in this server's memory: they reset when the server restarts and
are not shared between several server processes. That is fine for one server.
"""

import math
import threading
import time
from collections import defaultdict, deque
from dataclasses import dataclass
from typing import Callable

MINUTE = 60
HOUR = 60 * MINUTE
DAY = 24 * HOUR


@dataclass(frozen=True)
class Rule:
    name: str  # also part of the counter key, e.g. "messages-minute"
    limit: int  # 0 or less = no limit
    window: float  # seconds
    message: str  # shown to the user; "{wait}" becomes e.g. "40 seconds"


class RateLimited(Exception):
    def __init__(self, rule: Rule, retry_after: int):
        self.rule = rule
        self.retry_after = retry_after
        super().__init__(rule.message.format(wait=format_wait(retry_after)))


def format_wait(seconds: int) -> str:
    """40 -> "40 seconds", 150 -> "3 minutes", 7200 -> "2 hours"."""
    if seconds < MINUTE:
        return f"{seconds} second{'s' if seconds != 1 else ''}"
    if seconds < HOUR:
        minutes = math.ceil(seconds / MINUTE)
        return f"{minutes} minute{'s' if minutes != 1 else ''}"
    hours = math.ceil(seconds / HOUR)
    return f"{hours} hour{'s' if hours != 1 else ''}"


class RateLimiter:
    def __init__(self, clock: Callable[[], float] = time.monotonic):
        self._clock = clock
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def hit(self, checks: list[tuple[Rule, str]]) -> None:
        """
        Count one request against every (rule, key) pair, e.g.
        [(MESSAGES_PER_MINUTE, "ip:1.2.3.4"), (DAILY_CAP, "all")].
        Raises RateLimited (and counts nothing) if any rule is already full.
        """
        now = self._clock()
        with self._lock:
            active = [(rule, f"{rule.name}:{key}") for rule, key in checks if rule.limit > 0]
            for rule, counter in active:
                hits = self._hits[counter]
                while hits and hits[0] <= now - rule.window:
                    hits.popleft()
                if len(hits) >= rule.limit:
                    retry_after = max(1, math.ceil(hits[0] + rule.window - now))
                    raise RateLimited(rule, retry_after)
            for _, counter in active:
                self._hits[counter].append(now)
