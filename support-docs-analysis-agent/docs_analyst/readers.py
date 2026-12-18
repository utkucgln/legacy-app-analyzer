"""Read supported document bodies in order, with stable local source locations."""
import hashlib
import io
import os
import re
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator

from db_analyst import AnalysisError
from docx import Document
from docx.opc.exceptions import PackageNotFoundError
from docx.table import Table
from lxml.etree import XMLSyntaxError
from pypdf import PdfReader
from pypdf.errors import PyPdfError

FORMATS = {".docx", ".pdf", ".md", ".markdown", ".txt"}
MAX_BYTES = 50 * 1024**2
MAX_CHARACTERS = 2_000_000
MAX_BLOCKS = 20_000


@dataclass
class Block:
    location: str
    cells: list[str]
    section: str
    headers: tuple[str, ...] = ()


def _table(rows: list[tuple[str, list[str]]], section: str) -> Iterator[Block]:
    headers = ()
    for i, (location, cells) in enumerate(rows):
        if not any(cells):
            continue
        if i == 0 and len(rows) > 1 and re.search(
            r"\b(id|ref|reference|role|scenario|area|item|indicator|view|rule|feature|description|"
            r"requirement|acceptance|responsibility|decision|priority|expected|step|details|objective)\b",
            " ".join(cells), re.I
        ) and not re.search(r"\b[A-Z]+[-_.]\d+", " ".join(cells)):
            headers = tuple(cells)
            continue
        yield Block(location, cells, section, headers)


def _word(raw: bytes, warnings: list[str]) -> Iterator[Block]:
    with zipfile.ZipFile(io.BytesIO(raw)) as package:
        if sum(item.file_size for item in package.infolist()) > 150 * 1024**2:
            raise ValueError("Oversized DOCX")
        if any(name.startswith("word/media/") for name in package.namelist()):
            warnings.append("Embedded media not analysed.")
    document = Document(io.BytesIO(raw))
    headings: dict[int, str] = {}
    paragraph = table = 0
    for part in document.iter_inner_content():
        section = " > ".join(headings.values())
        if isinstance(part, Table):
            table += 1
            rows = [(f"Table {table}, row {i}", [cell.text.strip() for cell in row.cells])
                    for i, row in enumerate(part.rows, 1)]
            yield from _table(rows, section)
            continue
        paragraph += 1
        text = part.text.strip()
        if not text:
            continue
        if heading := re.match(r"Heading\s*(\d+)", part.style.name if part.style else "", re.I):
            level = int(heading[1])
            headings = {k: v for k, v in headings.items() if k < level}
            headings[level] = text
        else:
            yield Block(f"Paragraph {paragraph}", [text], section)


def _text(text: str, prefix: str = "") -> Iterator[Block]:
    lines = text.splitlines()
    section = ""
    i = 0
    while i < len(lines):
        line = lines[i].strip()
        i += 1
        if not line:
            continue
        if re.match(r"^#{1,6}\s+", line) or re.fullmatch(
            r"(?:\d+[\d.]*\s+)?(?:functional requirements|requirements|features|roles|business rules|"
            r"workflows?|out of scope|acceptance criteria|test cases|scenarios|open decisions|objectives):?", line, re.I
        ):
            section = line.lstrip("# ").strip()
        elif "|" in line and i < len(lines) and "|" in lines[i] and re.fullmatch(r"[\s:|-]+", lines[i]):
            rows = [(f"{prefix}Line {i}", [c.strip() for c in line.strip("|").split("|")])]
            i += 1
            while i < len(lines) and "|" in lines[i]:
                rows.append((f"{prefix}Line {i+1}", [c.strip() for c in lines[i].strip().strip("|").split("|")]))
                i += 1
            yield from _table(rows, section)
        else:
            yield Block(f"{prefix}Line {i}", [line], section)


def _read(raw: bytes, extension: str, warnings: list[str]) -> Iterator[Block]:
    if extension == ".docx":
        yield from _word(raw, warnings)
    elif extension == ".pdf":
        pdf = PdfReader(io.BytesIO(raw))
        if pdf.is_encrypted:
            raise ValueError("Encrypted PDF")
        for n, page in enumerate(pdf.pages, 1):
            text = page.extract_text() or ""
            if not text.strip():
                warnings.append(f"Page {n} has no selectable text; OCR not performed.")
            yield from _text(text, f"Page {n}, ")
    else:
        encoding = "utf-16" if raw.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig"
        yield from _text(raw.decode(encoding))


def discover(source: Path) -> tuple[list[dict], list[tuple[str, Block]]]:
    inventory, blocks = [], []
    hashes = {}
    characters = 0

    def failed(exc: OSError):
        inventory.append(dict(source=str(Path(exc.filename).relative_to(source)), status="unreadable directory"))

    if source.is_file():
        paths = [source]
    elif source.is_dir():
        paths = []
        for folder, dirs, names in os.walk(source, onerror=failed):
            parent = Path(folder)
            dirs[:] = sorted(d for d in dirs if not (parent / d).is_symlink() and not (parent / d).is_junction())
            paths.extend(parent / n for n in sorted(names) if Path(n).suffix.lower() in FORMATS)
    else:
        raise AnalysisError("Provide a readable document or directory.")
    for path in paths:
        if path.suffix.lower() not in FORMATS:
            raise AnalysisError("Supported formats: DOCX, text-based PDF, TXT and Markdown.")
        doc_id = f"D{len(inventory)+1}"
        entry = dict(id=doc_id, source=str(path.relative_to(source)) if path != source else path.name, warnings=[])
        inventory.append(entry)
        try:
            if path.name.startswith("~$") or path.is_symlink() or not path.is_file():
                entry["status"] = "temporary file or link"
                continue
            if path.stat().st_size > MAX_BYTES:
                entry["status"] = "over 50 MiB"
                continue
            raw = path.read_bytes()
            digest = hashlib.sha256(raw).digest()
            if digest in hashes:
                entry["status"] = "duplicate of " + hashes[digest]
                continue
            records = []
            count = 0
            for block in _read(raw, path.suffix.lower(), entry["warnings"]):
                count += sum(map(len, block.cells)) + len(block.section) + sum(map(len, block.headers))
                records.append((doc_id, block))
                if characters + count > MAX_CHARACTERS or len(blocks) + len(records) > MAX_BLOCKS:
                    raise AnalysisError("Input exceeds 2 million characters or 20,000 blocks. Split the collection.")
            if not records:
                entry["status"] = "no extractable body text"
                continue
            hashes[digest] = doc_id
            blocks.extend(records)
            characters += count
            entry.update(status="analysed", blocks=len(records))
        except (OSError, ValueError, KeyError, IndexError, zipfile.BadZipFile, PackageNotFoundError,
                XMLSyntaxError, PyPdfError, NotImplementedError) as exc:
            entry["status"] = f"unreadable or unsupported ({type(exc).__name__})"
    if not blocks:
        reasons = sorted({entry["status"] for entry in inventory})
        raise AnalysisError("No readable document body. Check file format, encryption, permissions and OCR. " + "; ".join(reasons))
    return inventory, blocks
