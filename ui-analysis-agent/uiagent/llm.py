"""Azure OpenAI chat client: API-key auth, strict JSON-schema output, optional image input, rate-limit aware retries."""
from __future__ import annotations

import base64
import http.client
import json
import logging
import ssl
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from uiagent.ratelimit import Throttle, is_quota_exhausted, server_wait

log = logging.getLogger("uiagent.llm")


class BudgetExceeded(RuntimeError):
    pass


class QuotaExhausted(BudgetExceeded):
    """The gateway's token quota for the period is used up (APIM llm-token-limit answers 403): stop instead of retrying."""


def _ssl_context() -> ssl.SSLContext:
    """Windows certificate store (internal CAs, TLS inspection) plus the bundled public roots.

    Python only reads roots already installed in the Windows store; servers that do not receive root certificate updates
    (for example Windows Server 2012 R2) may miss the roots that Azure endpoints chain to.
    """
    ctx = ssl.create_default_context()
    try:
        import certifi

        ctx.load_verify_locations(certifi.where())
    except (ImportError, OSError):
        pass
    return ctx


class LLM:
    def __init__(self, ai: dict, *, max_calls: int = 2000, timeout: int = 300, calls_log: Path | None = None) -> None:
        from uiagent.config import chat_url, request_headers

        self.url = chat_url(ai)
        self.model = ai["model"]
        self.timeout = timeout
        self.max_calls = max_calls
        self.calls = 0
        self.prompt_tokens = 0
        self.completion_tokens = 0
        self.calls_log = calls_log
        self._lock = threading.Lock()
        self._headers = {"Content-Type": "application/json", **request_headers(ai)}
        self._ssl = _ssl_context()
        self.throttle = Throttle(float((ai.get("retry") or {}).get("max_wait_s", 900)))
        self.exhausted = ""  # set once the gateway reports its token quota as used up

    def structured(self, agent: str, system: str, user: str, schema_name: str, schema: dict, *,
                   images: list[Path] | None = None, max_tokens: int = 4000) -> dict:
        with self._lock:
            if self.exhausted:
                raise QuotaExhausted(self.exhausted)
            if self.calls >= self.max_calls:
                raise BudgetExceeded(f"LLM call budget of {self.max_calls} reached")
            self.calls += 1
        content: Any = user
        if images:
            content = [{"type": "text", "text": user}] + [
                {"type": "image_url", "image_url": {"url": "data:image/png;base64," + base64.b64encode(p.read_bytes()).decode()}}
                for p in images if p.exists()]
        body = json.dumps({
            "model": self.model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": content}],
            "response_format": {"type": "json_schema", "json_schema": {"name": schema_name, "strict": True, "schema": schema}},
            "max_completion_tokens": max_tokens,
        }).encode("utf-8")
        last_error = ""
        failures = streak = 0  # failures: 5xx/network attempts; streak: consecutive 429 answers for this call
        throttled_s = 0.0
        while True:
            self.throttle.wait_turn()  # a 429 seen by any call pauses all calls of this process
            started = time.monotonic()
            req = urllib.request.Request(self.url, data=body, method="POST", headers=self._headers)
            try:
                with urllib.request.urlopen(req, timeout=self.timeout, context=self._ssl) as resp:  # noqa: S310 - operator-configured https endpoint
                    payload = json.loads(resp.read().decode("utf-8"))
                usage = payload.get("usage") or {}
                self.prompt_tokens += usage.get("prompt_tokens") or 0
                self.completion_tokens += usage.get("completion_tokens") or 0
                self._record(agent, 200, time.monotonic() - started, usage)
                if streak:
                    log.debug("%s: accepted after %d rate-limit answers (%.0fs waited)", agent, streak, throttled_s)
                choice = payload["choices"][0]
                if choice.get("finish_reason") == "length":
                    raise RuntimeError("model output truncated")
                return json.loads(choice["message"].get("content") or "{}")
            except urllib.error.HTTPError as exc:
                raw = ""
                try:
                    raw = exc.read().decode("utf-8", "replace")
                    err = json.loads(raw)
                    detail = err.get("error") if isinstance(err.get("error"), dict) else err  # Azure OpenAI or API Management shape
                    last_error = str(detail.get("code") or "") + (": " if detail.get("code") and detail.get("message") else "") + \
                        str(detail.get("message") or "")[:300]
                except (ValueError, AttributeError):
                    last_error = raw[:300]
                self._record(agent, exc.code, time.monotonic() - started, {}, last_error)
                wait = server_wait(exc.headers, last_error)
                if is_quota_exhausted(exc.code, last_error):
                    self.exhausted = (f"the gateway's token quota is used up (HTTP 403: {last_error[:200]}). Results so far are kept; "
                                      "run again with --resume after the quota period resets or the quota is raised")
                    log.error("%s", self.exhausted)
                    raise QuotaExhausted(self.exhausted) from None
                if exc.code == 429:
                    streak += 1
                    delay = self.throttle.note_429(wait, streak)
                    if throttled_s + delay > self.throttle.max_wait_s:
                        raise RuntimeError(f"model call failed: still rate-limited (HTTP 429) after waiting {throttled_s:.0f}s "
                                           f"({streak} attempts); the deployment is saturated. Raise ai.retry.max_wait_s, add PTU "
                                           f"capacity, or run outside peak hours. {last_error}") from None
                    throttled_s += delay
                    self._log_throttle(agent, wait, delay, streak, throttled_s)
                    continue
                if exc.code in (500, 502, 503, 504) and failures < 5:
                    failures += 1
                    time.sleep(min(60.0, wait if wait is not None else 3 * 2 ** failures))
                    continue
                raise RuntimeError(f"model call failed: HTTP {exc.code} {last_error}") from None
            except (urllib.error.URLError, TimeoutError, ConnectionError, http.client.HTTPException) as exc:
                last_error = type(exc).__name__
                self._record(agent, "network", time.monotonic() - started, {}, last_error)
                if failures < 5:
                    failures += 1
                    time.sleep(2 * 2 ** failures)
                    continue
                raise RuntimeError(f"model call failed after retries: {last_error}") from None

    def _log_throttle(self, agent: str, wait: float | None, delay: float, streak: int, waited: float) -> None:
        """Under sustained PTU load every call is throttled: one warning every 5 minutes with totals, details at debug level."""
        log.debug("%s: rate-limited (HTTP 429%s); waiting %.1fs (attempt %d, %.0fs so far)", agent,
                  f", server asked {wait:.1f}s" if wait is not None else "", delay, streak, waited)
        if self.throttle.should_warn():
            log.warning("model deployment is rate-limiting (HTTP 429): waiting as instructed and retrying (%s). The run continues; "
                        "it only slows down.", self.throttle.summary())

    def _record(self, agent: str, status: Any, seconds: float, usage: dict, error: str = "") -> None:
        if not self.calls_log:
            return
        with self._lock, self.calls_log.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "agent": agent, "status": status, "seconds": round(seconds, 2),
                                 "prompt_tokens": usage.get("prompt_tokens"), "completion_tokens": usage.get("completion_tokens"),
                                 "error": error}) + "\n")
