"""Read-only, single-pass discovery. Archive members are streamed, never extracted."""
import codecs
import gzip
import hashlib
import os
import re
import zipfile
import zlib
from collections import Counter
from pathlib import Path
from typing import BinaryIO, Iterator

from db_analyst import AnalysisError

from .analysis import merge, observe, summarise
from .events import ACCESS, DATE, EXCEPTION, LEVEL_PREFIX, events

MAX_FILE = 512 * 1024**2
MAX_TOTAL = 8 * 1024**3
MAX_SOURCES = 20_000
MAX_LINE = 65_536
NAMED = re.compile(r"(?:^|[._-])(?:log|logs|out|err|trace|jsonl|ndjson|stdout|stderr|syslog|messages)(?:[._-]|$)", re.I)
READ_ERRORS = (OSError, EOFError, zipfile.BadZipFile, zlib.error, NotImplementedError, UnicodeError)


class Skip(Exception):
    """A known discovery limit or unsupported input."""


class Scan:
    def __init__(self, root: Path):
        self.root = root
        self.remaining = MAX_TOTAL
        self.files: list[dict] = []
        self.patterns: dict = {}
        self.days: dict[str, Counter] = {}
        self.hashes: dict[bytes, str] = {}
        self.limits: list[str] = []

    def _lines(self, stream: BinaryIO, stats: dict, digest) -> Iterator[str]:
        decoder = None
        tail = ""
        while True:
            chunk = stream.read(min(65536, self.remaining + 1))
            stats["bytes"] += len(chunk)
            self.remaining -= len(chunk)
            if self.remaining < 0:
                raise Skip("total byte limit")
            if stats["bytes"] > MAX_FILE:
                raise Skip("file byte limit")
            first = decoder is None
            if first:
                if not chunk:
                    raise Skip("empty")
                utf16 = chunk.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE))
                if not utf16 and b"\x00" in chunk:
                    raise Skip("binary")
                decoder = codecs.getincrementaldecoder("utf-16" if utf16 else "utf-8-sig")(errors="replace")
            digest.update(chunk)
            text = decoder.decode(chunk, final=not chunk)
            stats["replacement_chars"] += text.count("\ufffd")
            if first and not NAMED.search(re.split(r"[!\\/]", stats["source"])[-1]):
                if not any(DATE.match(s) or ACCESS.search(s) or LEVEL_PREFIX.match(s) or EXCEPTION.match(s) or
                           (s.startswith("{") and ("message" in s or "level" in s or "msg" in s))
                           for s in (line.strip() for line in text.splitlines()[:100])):
                    raise Skip("no log signature")
            parts = (tail + text).split("\n")
            tail = parts.pop()
            for line in parts:
                if len(line) > MAX_LINE:
                    raise Skip("line length limit")
                yield line
            if len(tail) > MAX_LINE:
                raise Skip("line length limit")
            if not chunk:
                if tail:
                    yield tail
                return

    def _consume(self, stream: BinaryIO, source: str) -> None:
        stats = dict(source=source, bytes=0, lines=0, replacement_chars=0, unrecognised_lines=0, events=0)
        digest = hashlib.sha256()
        local: dict = {}
        days: dict[str, Counter] = {}
        try:
            for event in events(self._lines(stream, stats, digest), stats):
                observe(local, event, source)
                stats["events"] += 1
                day = event.time[:10] or "undated"
                days.setdefault(day, Counter())[event.level] += 1
            if not local:
                raise Skip("no recognised events")
        except Skip as exc:
            stats.update(status="skipped", reason=str(exc), events=0)
        except READ_ERRORS as exc:
            stats.update(status="skipped", reason=type(exc).__name__, events=0)
        else:
            key = digest.digest()
            if key in self.hashes:
                stats.update(status="duplicate", duplicate_of=self.hashes[key], events=0)
            else:
                self.hashes[key] = source
                stats["status"] = "analysed"
                merge(self.patterns, local)
                for day, counts in days.items():
                    self.days.setdefault(day, Counter()).update(counts)
        self.files.append(stats)

    def _skip(self, name: str, reason: str) -> None:
        self.files.append(dict(source=name, status="skipped", reason=reason))

    def _stop(self) -> bool:
        if not self.limits:
            if self.remaining <= 0:
                self.limits.append("Total read budget exhausted; remaining files not examined.")
            if len(self.files) >= MAX_SOURCES:
                self.limits.append("Source count budget exhausted; remaining files not examined.")
        return bool(self.limits)

    def _file(self, path: Path, name: str) -> None:
        if path.suffix.lower() == ".zip":
            with zipfile.ZipFile(path) as archive:
                if not archive.filelist:
                    self._skip(name, "empty archive")
                for info in archive.infolist():
                    if self._stop():
                        break
                    if info.is_dir():
                        continue
                    member = name + "!" + info.filename
                    if info.flag_bits & 1 or info.file_size > MAX_FILE:
                        self._skip(member, "encrypted or exceeds file limit")
                        continue
                    try:
                        with archive.open(info) as stream:
                            self._consume(stream, member)
                    except READ_ERRORS as exc:
                        self._skip(member, type(exc).__name__)
        elif path.suffix.lower() in (".gz", ".gzip"):
            with gzip.open(path, "rb") as stream:
                self._consume(stream, name)
        else:
            if path.stat().st_size > MAX_FILE:
                self._skip(name, "file byte limit")
                return
            with path.open("rb") as stream:
                self._consume(stream, name)

    def run(self) -> dict:
        def failed(exc: OSError):
            self._skip(str(Path(exc.filename).relative_to(self.root)) if exc.filename else ".", type(exc).__name__)

        for folder, dirs, files in os.walk(self.root, onerror=failed, followlinks=False):
            if self._stop():
                break
            dirs.sort()
            for sub in dirs.copy():
                path = Path(folder) / sub
                if path.is_symlink() or path.is_junction():
                    dirs.remove(sub)
                    self._skip(str(path.relative_to(self.root)), "directory link")
            for filename in sorted(files):
                if self._stop():
                    break
                path = Path(folder) / filename
                name = str(path.relative_to(self.root))
                try:
                    if path.is_symlink() or not path.is_file():
                        self._skip(name, "link or non-regular file")
                    else:
                        self._file(path, name)
                except READ_ERRORS as exc:
                    self._skip(name, type(exc).__name__)
        if not self.patterns:
            reasons = Counter(f.get("reason") for f in self.files)
            raise AnalysisError("No readable application log events. Check directory, formats and permissions. "
                                + ", ".join(f"{k}: {v}" for k, v in reasons.items()))
        result = summarise(self.patterns)
        counts = Counter(f["status"] for f in self.files)
        if any(r["kind"] == "overflow" for r in result["patterns"]):
            self.limits.append("Pattern budget reached; additional patterns combined by severity.")
        result.update(files=self.files, analysed=counts["analysed"], skipped=counts["skipped"],
                      duplicates=counts["duplicate"], timeline=dict(sorted(self.days.items())), limits=self.limits)
        return result
