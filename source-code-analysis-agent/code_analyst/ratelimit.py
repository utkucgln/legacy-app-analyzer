"""Rate-limit (HTTP 429) and quota handling for Azure OpenAI deployments behind API Management.

- Provisioned (PTU) deployments answer 429 immediately when utilisation reaches 100%, with `retry-after-ms` and
  `retry-after` headers. This is a traffic-management signal, not a failure: wait the indicated time and retry.
- Standard deployments answer 429 when the tokens-per-minute limit is reached, usually with a `retry-after` header.
- The APIM `llm-token-limit` policy answers 429 (with `Retry-After`) for its tokens-per-minute limit and 403 when the
  token quota of the period is used up; retrying the 403 is pointless until the period resets.

Throttle keeps one cool-down per process, so concurrent calls back off together instead of hammering a saturated
deployment, and counts the 429 responses and the time spent waiting for the run summary."""
from __future__ import annotations

import random
import re
import threading
import time
from email.utils import parsedate_to_datetime

_MSG_WAIT = re.compile(r"retry (?:after|in)\s+(\d+(?:\.\d+)?)\s*(ms|milliseconds?|s\b|secs?\b|seconds?)?", re.I)
_RATE = re.compile(r"\b429\b|too many requests|rate.?limit|exceeded .*(?:token|call|request) rate|retry after", re.I)
_QUOTA = re.compile(r"quota", re.I)


def server_wait(headers=None, text: str = "") -> float | None:
    """Seconds the server asked to wait: retry-after-ms, retry-after (seconds or HTTP date), or 'retry after N seconds' in the message."""
    if headers is not None:
        ms = headers.get("retry-after-ms") or headers.get("x-ms-retry-after-ms")
        if ms:
            try:
                return max(0.0, float(ms) / 1000.0)
            except ValueError:
                pass
        ra = headers.get("retry-after")
        if ra:
            try:
                return max(0.0, float(ra))
            except ValueError:
                try:
                    return max(0.0, parsedate_to_datetime(ra).timestamp() - time.time())
                except (TypeError, ValueError):
                    pass
    m = _MSG_WAIT.search(text or "")
    if m:
        value = float(m.group(1))
        return value / 1000.0 if (m.group(2) or "s").lower().startswith("m") else value
    return None


def is_rate_limited(status: int | None, text: str = "") -> bool:
    return status == 429 or (status is None and bool(_RATE.search(text or "")))


def is_quota_exhausted(status: int | None, text: str = "") -> bool:
    """APIM token quota (llm-token-limit token-quota) or a subscription quota: 403 mentioning a quota."""
    return (status == 403 or (status is None and bool(re.search(r"\b403\b|forbidden", text or "", re.I)))) and bool(_QUOTA.search(text or ""))


class Throttle:
    def __init__(self, max_wait_s: float = 900.0, fallback_s: float = 2.0, fallback_cap_s: float = 60.0) -> None:
        self.max_wait_s = float(max_wait_s)
        self.fallback_s = fallback_s
        self.fallback_cap_s = fallback_cap_s
        self._lock = threading.Lock()
        self._not_before = 0.0
        self.events = 0
        self.waited_s = 0.0

    def backoff(self, server_s: float | None, streak: int) -> float:
        """The server's wait if given, else exponential back-off; plus up to 20% jitter so parallel callers spread out."""
        base = server_s if server_s is not None else min(self.fallback_cap_s, self.fallback_s * 2 ** max(0, streak - 1))
        return max(0.2, base) * (1.0 + random.uniform(0.0, 0.2))

    def note_429(self, server_s: float | None, streak: int) -> float:
        delay = self.backoff(server_s, streak)
        with self._lock:
            self.events += 1
            self._not_before = max(self._not_before, time.monotonic() + delay)
        return delay

    def remaining(self) -> float:
        with self._lock:
            return max(0.0, self._not_before - time.monotonic())

    def wait_turn(self) -> float:
        """Block until the shared cool-down has passed (synchronous callers)."""
        slept = 0.0
        while True:
            left = self.remaining()
            if left <= 0:
                break
            time.sleep(min(left, 5.0))
            slept += min(left, 5.0)
        if slept:
            self.add_wait(slept)
        return slept

    def add_wait(self, seconds: float) -> None:
        with self._lock:
            self.waited_s += seconds

    def should_warn(self, every_s: float = 300.0) -> bool:
        """At most one rate-limit warning per interval: under sustained PTU load nearly every call is throttled."""
        now = time.monotonic()
        with self._lock:
            if now - getattr(self, "_warned_at", -1e9) >= every_s:
                self._warned_at = now
                return True
            return False

    def summary(self) -> str:
        return f"{self.events} rate-limit answers and {self.waited_s:.0f}s waited so far in this run"


TRANSIENT = re.compile(r"dns error|ENOTFOUND|ECONNRESET|ETIMEDOUT|ECONNREFUSED|connection (reset|refused|closed)|timed? ?out|"
                       r"\b(500|502|503|504)\b|temporarily|overloaded|socket hang up", re.I)


class SdkErrorPolicy:
    """Decides the answer of a GitHub Copilot SDK `on_error_occurred` hook. Counters are per error streak: call reset()
    whenever a model response arrives, so a long session with occasional 429s is never aborted for the total count."""

    def __init__(self, throttle: Throttle, max_transient: int = 5, touch=None) -> None:
        self.throttle = throttle
        self.max_transient = max_transient
        self.touch = touch or (lambda: None)  # keeps the caller's stall watchdog quiet while we wait
        self.reset()

    def reset(self) -> None:
        self.rate_streak = 0
        self.rate_waited = 0.0
        self.transient = 0

    async def decide(self, text: str) -> tuple[dict, str]:
        """Returns (hook result, kind); kind is quota, rate_limit, rate_limit_exhausted, transient or fatal."""
        import asyncio

        abort = {"errorHandling": "abort"}
        if is_quota_exhausted(None, text):
            return abort, "quota"
        if is_rate_limited(None, text):
            self.rate_streak += 1
            delay = self.throttle.note_429(server_wait(None, text), self.rate_streak)
            if self.rate_waited + delay > self.throttle.max_wait_s:
                return abort, "rate_limit_exhausted"
            self.rate_waited += delay
            await self._sleep(delay, asyncio, rate_limit=True)
            return {"errorHandling": "retry", "retryCount": 1}, "rate_limit"
        if TRANSIENT.search(text or "") and self.transient < self.max_transient:
            self.transient += 1
            await self._sleep(min(60.0, 5.0 * 2 ** (self.transient - 1)), asyncio, rate_limit=False)
            return {"errorHandling": "retry", "retryCount": 1}, "transient"
        return abort, "fatal"

    async def _sleep(self, seconds: float, asyncio, rate_limit: bool) -> None:
        left = seconds
        while left > 0:
            self.touch()
            await asyncio.sleep(min(left, 10.0))
            left -= 10.0
        self.touch()
        if rate_limit:
            self.throttle.add_wait(seconds)
