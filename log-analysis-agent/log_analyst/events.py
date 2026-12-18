"""Streaming event recognition. Raw messages never leave the parser."""
import json
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Iterable, Iterator

LEVEL = re.compile(r"\b(TRACE|DEBUG|INFO|NOTICE|WARN(?:ING)?|ERROR|SEVERE|CRITICAL|FATAL|ALERT)\b", re.I)
ALIASES = {"WARNING": "WARN", "SEVERE": "ERROR", "CRITICAL": "FATAL", "ALERT": "ERROR", "NOTICE": "INFO"}
DATE = re.compile(r"^\[?(\d{4}[-/]\d\d[-/]\d\d[ T]\d\d:\d\d:\d\d(?:[.,]\d+)?(?:Z|[+-]\d\d:?\d\d)?"
                  r"|\w{3} \d{1,2}, \d{4} \d{1,2}:\d\d:\d\d [AP]M"
                  r"|\d{1,2}-[A-Za-z]{3}-\d{4} \d\d:\d\d:\d\d(?:\.\d+)?)")
ACCESS = re.compile(r'\[(\d\d/[A-Za-z]{3}/\d{4}:\d\d:\d\d:\d\d [+-]\d{4})\]\s+"?'
                    r'(GET|POST|PUT|DELETE|PATCH|OPTIONS|HEAD)\s+(\S+)\s+\S+"?\s+([1-5]\d{2})\b')
LEVEL_PREFIX = re.compile(r"^(?:\[[^\]]{1,80}\]\s*)?\[?" + LEVEL.pattern, re.I)
JUL_LEVEL = re.compile(LEVEL.pattern + ":", re.I)
EXCEPTION = re.compile(r"\b((?:[\w$]+\.)*[\w$]*(?:Exception|Error))\b")
LOGGER = re.compile(r"(?:\b[a-zA-Z_$][\w$]*\.){2,}[A-Z][\w$]*\b")
DURATION = re.compile(r"\b(?:duration(?:_?ms)?|elapsed(?:_?ms)?|latency(?:_?ms)?|took|in|time_ms)"
                      r"[=: ]+(\d{1,9})(?:\.\d+)?\s*(ms\b|milliseconds?\b)?", re.I)
SIGNALS = {
    "database": r"sql|jdbc|database|deadlock|connection pool|hibernate|mysql|transaction rollback",
    "remote call": r"https?://|soap|webservice|restclient|socket|integration|client\b|upstream",
    "messaging": r"\b(jms|queue|kafka|amqp|topic|broker)\b",
    "scheduled work": r"job\b|batch|scheduler|quartz|cron\b|scheduled",
    "payments": r"payment|transfer|refund|settlement|commission",
    "synchronisation": r"\bsync\b|synchroni[sz]|replication|import\b|export\b",
    "identity": r"authentication|authori[sz]ation|login|logout|sign.in|access denied|unauthori[sz]ed",
    "lifecycle": r"startup|shutdown|starting |stopping |deploying|undeploying|initiali[sz]ing",
    "timeout": r"time.?out|timed out",
    "retry": r"\bretr(?:y|ies|ying)\b",
    "capacity": r"outofmemory|heap space|no space left|pool exhausted|too many connections|disk full",
    "connectivity": r"connection (?:reset|refused|lost)|unknownhost|connectexception|broken pipe",
    "failure": r"\b(?:failed|failure|aborted|rejected|rollback|denied)\b",
}
RULES = [(name, re.compile(pattern, re.I)) for name, pattern in SIGNALS.items()]
SAFE_WORDS = set("""
access account action api application authentication authorization batch broker cache call client closed commission
completed connection database deadlock denied disk download duplicate elapsed error exception exhausted export failed
failure file finished for found from full heap http import in insert invalid job login logout lost memory message
missing moved ms no not null of operation order out payment pool processing queue query read received refused
request reset response retry retrying rollback running scheduled scheduler sent server service shutdown socket
sql start started starting startup status stop stopped stopping success successful sync timed timeout to took
transaction transfer unavailable update upload validation warning write
""".split())


def masked(message: str) -> str:
    # Retain only known diagnostic words, never arbitrary values, URLs or payloads.
    tokens = re.sub(r"""(?:https?://|[\w.-]+[=:])\S+|'[^']*'|"[^"]*"|\S+@\S+""", " * ", message[:512], flags=re.I)
    result = []
    for word in re.findall(r"[\w*.-]+", tokens.lower()):
        if word in SAFE_WORDS:
            result.append(word)
        elif not result or result[-1] != "*":
            result.append("*")
    return " ".join(result)[:180] or "*"


def timestamp(value: str) -> str:
    try:
        if value[:4].isdigit():
            dt = datetime.fromisoformat(value.replace("/", "-").replace(",", "."))
        elif "/" in value:
            dt = datetime.strptime(value, "%d/%b/%Y:%H:%M:%S %z")
        elif "," in value:
            dt = datetime.strptime(value, "%b %d, %Y %I:%M:%S %p")
        else:
            dt = datetime.strptime(value.split(".")[0], "%d-%b-%Y %H:%M:%S")
        if dt.tzinfo:
            dt = dt.astimezone(timezone.utc)
        return dt.isoformat(timespec="seconds")
    except (ValueError, OverflowError):
        return ""


@dataclass
class Event:
    line: int
    time: str
    level: str
    text: str
    kind: str
    component: str = ""
    status: int = 0
    duration: int | None = None
    cause: str = ""

    def add_trace(self, text: str) -> None:
        for match in EXCEPTION.finditer(text):
            self.cause = match[1].split(".")[-1][:100]
            if self.level in ("UNKNOWN", "INFO", "DEBUG", "TRACE"):
                self.level = "ERROR"
        if len(self.text) < 4096:
            self.text += " " + text[:4096 - len(self.text)]


def _header(line: int, text: str) -> Event | None:
    if text.startswith("{"):
        try:
            obj = json.loads(text)
        except (ValueError, RecursionError):
            return None
        if not isinstance(obj, dict):
            return None
        level = str(obj.get("level") or obj.get("severity") or obj.get("log.level") or "").upper()
        date = str(obj.get("@timestamp") or obj.get("timestamp") or obj.get("time") or "")
        if not LEVEL.fullmatch(level) and not (date and ("message" in obj or "msg" in obj)):
            return None
        message = str(obj.get("message") or obj.get("msg") or "")
        logger = LOGGER.fullmatch(str(obj.get("logger") or obj.get("logger_name") or ""))
        event = Event(line, timestamp(date), ALIASES.get(level, level) if LEVEL.fullmatch(level) else "UNKNOWN",
                      message[:4096], "JSON", logger[0][:150] if logger else "")
        for key in ("duration_ms", "durationMs", "elapsed_ms", "latency_ms"):
            if re.fullmatch(r"\d{1,9}(?:\.\d+)?", str(obj.get(key))):
                event.duration = int(float(obj[key]))
                break
        if re.fullmatch("[1-5][0-9]{2}", str(obj.get("status"))):
            event.status = int(obj["status"])
        event.add_trace(str(obj.get("exception") or obj.get("stack_trace") or "")[:4096])
        return event
    if access := ACCESS.search(text[:4096]):
        route = access[3].split("?")[0].split(";")[0].split("#")[0]
        route = "/".join(p if re.fullmatch(r"[a-zA-Z_.-]{0,48}", p) else "*" for p in route.split("/"))
        return Event(line, timestamp(access[1]), "INFO", "", "HTTP", f"{access[2]} {route[:180]}", int(access[4]))
    date = DATE.match(text)
    level = LEVEL.search(text[:160]) if date else LEVEL_PREFIX.match(text)
    if not date and not level and not EXCEPTION.match(text):
        return None
    severity = level[1].upper() if level else "UNKNOWN"
    logger = LOGGER.search(text[:256])
    header = level or date
    message = text[header.end():] if header else text
    if " - " in message:
        message = message.split(" - ", 1)[1]
    return Event(line, timestamp(date[1]) if date else "", ALIASES.get(severity, severity),
                 message[:4096], "text", logger[0][:150] if logger else "")


def events(lines: Iterable[str], stats: dict) -> Iterator[Event]:
    pending = None
    for n, raw in enumerate(lines, 1):
        stats["lines"] = n
        text = raw.strip()
        if not text:
            continue
        if pending and (text.startswith(("at ", "Caused by:", "Suppressed:", "... ")) or EXCEPTION.match(text)):
            pending.add_trace(text)
            continue
        current = _header(n, text)
        if not current:
            stats["unrecognised_lines"] += 1
            continue
        if (pending and pending.level == "UNKNOWN" and pending.time and pending.kind == "text"
                and not current.time and JUL_LEVEL.match(text)):
            # java.util.logging prints the date and class on the preceding line.
            current.time, current.component, current.line = pending.time, pending.component, pending.line
        elif pending:
            yield pending
        pending = current
        if current.status >= 500 and current.level != "FATAL":
            current.level = "ERROR"
        elif 400 <= current.status < 500 and current.level in ("INFO", "UNKNOWN"):
            current.level = "WARN"
        if not current.cause and (cause := EXCEPTION.search(current.text)):
            current.cause = cause[1].split(".")[-1][:100]
            if current.level == "UNKNOWN":
                current.level = "ERROR"
        if current.duration is None and (duration := DURATION.search(current.text)):
            if duration[2] or "ms" in duration[0].lower():
                current.duration = int(duration[1])
    if pending:
        yield pending
