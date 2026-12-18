"""Confidential local views of the same structured evidence."""
import html
import json
import re
from collections import Counter
from pathlib import Path


def _escape(value) -> str:
    return html.escape(" ".join(str(value).splitlines())) if value is not None else "-"


def _md(value) -> str:
    return re.sub(r"([\\`*_\[\]|~#!])", r"\\\1", _escape(value))


def _counts(counts: dict) -> str:
    return ", ".join(f"{k}: {v}" for k, v in Counter(counts).most_common()) or "None observed"


def write_reports(out: Path, data: dict) -> None:
    page = ["""<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Application log assessment</title>
<style>body{margin:3% auto;width:94%;max-width:1500px;color:#193351;font:16px/1.5 Segoe UI,sans-serif}
h1,h2{border-bottom:3px solid #087e80}div{overflow:auto}table{width:100%;border-collapse:collapse}
th,td{padding:.45em;text-align:left;vertical-align:top;overflow-wrap:anywhere;min-width:5em}
th{background:#173450;color:white}tr:nth-child(even){background:#eef5f7}
@media print{div{overflow:visible}td,th{font-size:9pt;min-width:0}tr{break-inside:avoid}}</style><body>"""]
    md = []

    def text(value, tag="p"):
        page.append(f"<{tag}>{_escape(value)}</{tag}>")
        md.append({"p": "", "h1": "# ", "h2": "## "}[tag] + _md(value) + "\n")

    def table(headers, rows):
        page.append("<div><table><thead><tr>" + "".join(f"<th>{h}</th>" for h in headers) + "</tr></thead><tbody>")
        md.extend(["| " + " | ".join(headers) + " |", "|" + "---|" * len(headers)])
        for row in rows:
            page.append("<tr>" + "".join(f"<td>{_escape(v)}</td>" for v in row) + "</tr>")
            md.append("| " + " | ".join(_md(v) for v in row) + " |")
        page.append("</tbody></table></div>")
        md.append("")

    text("Application log assessment", "h1")
    text(f"Confidential | {data['created_utc']} | {data['events']:,} events | {data['analysed']} unique sources | "
         f"{data['duplicates']} duplicates | {data['skipped']} skipped")
    for warning in data["limits"]:
        text("Incomplete coverage: " + warning)
    text("Event severity: " + _counts(data["levels"]))
    text("HTTP responses: " + _counts(data["statuses"]))
    text("Only recognised events are counted. Whole-file copies are excluded; overlapping rotations can still "
         "repeat events. Signals may overlap and are not proof of a dependency or cause. A log count is not a transaction count.")
    text("Operations and modernisation | AI hypotheses", "h2")
    review = data["ai_review"]
    text(review["assessment"])
    table(["Evidence", "Observation", "Action", "How to validate"],
          ([r["ref"], r["observation"], r["recommendation"], r["validation"]] for r in review["reviews"]))
    text(review["migration"])
    text("TOTAL covers all recognised events. Selected pattern IDs supplied to AI: " + ", ".join(review["scope"][1:]))
    rows = data["patterns"]
    text("Activity and integration signals", "h2")
    table(["Signal", "Events", "Error or fatal", "Example patterns"],
          ([tag, count, sum(r["count"] for r in rows if tag in r["signals"] and r["level"] in ("ERROR", "FATAL")),
            ", ".join([r["id"] for r in rows if tag in r["signals"]][:10])] for tag, count in data["signals"].most_common()))
    text("Daily timeline", "h2")
    text("Explicit offsets converted to UTC. Other timestamps use the source clock; confirm time zones before correlation.")
    table(["Date", "Events", "Severity"], ([day, counts.total(), _counts(counts)] for day, counts in data["timeline"].items()))
    text("HTTP activity and explicit timings", "h2")
    text("Timings use only labelled milliseconds. Slow operation means at least 10 seconds. Query strings and session parameters are omitted.")
    table(["ID", "Route or component", "Calls or events", "Status counts", "Timed", "Mean ms", "Max ms"],
          ([r["id"], r["component"], r["count"], _counts(r["statuses"]), r["duration_count"], r["mean_ms"], r["max_ms"]]
           for r in rows if r["statuses"] or r["duration_count"]))
    text("Recurring issues and behaviour patterns", "h2")
    text("Examples retain only selected diagnostic words. * denotes masked content. Each reference points to one "
         "example, not necessarily the earliest occurrence. Use the original evidence for confirmation.")
    table(["ID", "Level", "Events", "Component / exception", "Signals", "Masked example", "First / last", "File : line"],
          ([r["id"], r["level"], r["count"], " ".join([r["component"], r["cause"]]), ", ".join(r["signals"]),
            r["example"], f"{r['first']} / {r['last']}", f"{r['source']}:{r['line']}"] for r in rows))
    text("Discovery and coverage", "h2")
    table(["Source", "Status", "Reason or duplicate of", "Bytes read", "Lines", "Unrecognised", "Replacement characters", "Events"],
          ([f["source"], f["status"], f.get("reason") or f.get("duplicate_of"), f.get("bytes"), f.get("lines"),
            f.get("unrecognised_lines"), f.get("replacement_chars"), f.get("events")] for f in data["files"]))
    out.mkdir(parents=True, exist_ok=False)
    (out / "analysis.json").write_text(json.dumps(data, indent=2, ensure_ascii=True), encoding="utf-8")
    (out / "report.md").write_text("\n".join(md), encoding="utf-8")
    (out / "report.html").write_text("\n".join(page) + "</body></html>", encoding="utf-8")
