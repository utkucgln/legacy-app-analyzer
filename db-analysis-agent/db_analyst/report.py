"""Self-contained reports built from the same evidence as the machine-readable export."""
import html
import json
import re
from pathlib import Path

from .catalog import MAX_COLUMNS, MAX_ROWS, MAX_TABLES


def _text(value) -> str:
    return html.escape(str(value) if value is not None else "-", quote=True)


def _md(value) -> str:
    return re.sub(r"([\\`*_\[\]|~#!])", r"\\\1", " ".join(_text(value).splitlines()))


def write_reports(out: Path, data: dict) -> None:
    page = ["""<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Database modernisation</title>
<style>body{font:16px/1.5 Segoe UI,sans-serif;color:#173450;margin:3% auto;width:92%;max-width:1400px}
h1,h2{border-bottom:3px solid #007d80}section{overflow:auto}table{width:100%;border-collapse:collapse}
td,th{padding:.45em;text-align:left;vertical-align:top;overflow-wrap:anywhere;min-width:5em}
th{background:#173450;color:white}tr:nth-child(even){background:#edf5f7}p{white-space:pre-wrap}
@media print{section{overflow:visible}td,th{min-width:0;font-size:9pt}tr{break-inside:avoid}}</style><body>"""]
    md = []

    def heading(level, title):
        page.append(f"<h{level}>{_text(title)}</h{level}>")
        md.append("#" * level + " " + _md(title) + "\n")

    def paragraph(text):
        page.append(f"<p>{_text(text)}</p>")
        md.append(_md(text) + "\n")

    def grid(headers, rows):
        page.append("<section><table><thead><tr>" + "".join(f"<th>{h}</th>" for h in headers) + "</tr></thead><tbody>")
        md.extend(["| " + " | ".join(headers) + " |", "|" + "---|" * len(headers)])
        for row in rows:
            page.append("<tr>" + "".join(f"<td>{_text(v)}</td>" for v in row) + "</tr>")
            md.append("| " + " | ".join(_md(v) for v in row) + " |")
        page.append("</tbody></table></section>")
        md.append("")

    heading(1, "Database modernisation assessment")
    paragraph(f"MySQL {data['version']} | {data['created_utc']} | Read-only | Confidential")
    paragraph("Only objects visible to the supplied account are covered. Missing keys, routines, triggers, events or "
              "definitions may reflect permissions. Rows and storage are catalog estimates, not measured usage. "
              "SQL keyword signals and name-based classifications are heuristics. Validate with the DBA.")
    grid(["Schema", "Base tables", "Views", "Columns", "Indexes", "Foreign keys", "Logic objects"],
         ([s["schema"], sum(t["kind"] == "BASE TABLE" for t in s["tables"]), sum(t["kind"] == "VIEW" for t in s["tables"]),
           *(sum(len(t[k]) for t in s["tables"]) for k in ("columns", "indexes", "foreign_keys")), len(s["logic"])]
          for s in data["schemas"]))
    if data["profiling"]:
        paragraph(f"Local aggregates: up to {MAX_TABLES} InnoDB base tables, {MAX_COLUMNS} eligible columns and "
                  f"{MAX_ROWS} unordered rows per table. Not random or representative. Distinct counts exclude NULLs.")
    else:
        paragraph("Application data profiling was not requested.")
    heading(2, "Evidence-based findings")
    grid(["ID", "Priority", "Evidence", "Next action"], ([f["ref"], f["severity"], f["evidence"], f["action"]] for f in data["findings"]))
    heading(2, "AI assessment and migration plan - validate with application owners")
    for review in data["ai_reviews"]:
        paragraph("Scope: " + ", ".join(review["scope"]))
        paragraph(review["assessment"])
        grid(["ID", "Observation", "Recommendation", "Validation"],
             ([r["ref"], r["observation"], r["recommendation"], r["validation"]] for r in review["reviews"]))
        paragraph(review["migration"])
    for schema in data["schemas"]:
        heading(2, schema["id"] + " | " + schema["schema"])
        for warning in schema["warnings"]:
            paragraph("Coverage warning: " + warning)
        tables = schema["tables"]
        grid(["ID", "Name", "Kind", "Engine", "Collation", "Est. rows", "Data bytes", "Index bytes"],
             ([t["id"], t["tbl"], t["kind"], t["engine"], t["collation_name"], t["estimated_rows"], t["data_bytes"], t["index_bytes"]]
              for t in tables))
        heading(3, "Declared relationships")
        grid(["ID", "Constraint", "Columns", "Parent", "Parent columns", "On update", "On delete"],
             ([t["id"], f["fk"], ", ".join(c["col"] for c in f["columns"]), f"{f['parent_schema']}.{f['parent_table']}",
               ", ".join(c["parent_col"] for c in f["columns"]), f["on_update"], f["on_delete"]]
              for t in tables for f in t["foreign_keys"]))
        heading(3, "Views, routines, triggers and scheduled events")
        grid(["ID", "Object", "Kind", "Context", "Definition visible", "Keyword signals"],
             ([o["id"], o["obj"], o["kind"], " ".join(str(o[k]) for k in (
                 "tbl", "timing", "operation", "security_type", "access_mode", "event_status", "schedule_type",
                 "frequency", "units") if o.get(k)), o["definition_visible"], ", ".join(o["signals"])] for o in schema["logic"]))
        for table in tables:
            heading(3, table["id"] + " | " + table["tbl"])
            grid(["Column", "Type", "Nullable", "Non-null default", "Key", "Extra", "Collation", "Sensitive?"],
                 ([c["col"], c["type_display"], c["nullable"], bool(c["has_default"]), c["key_type"], c["extra"],
                   c["collation_name"], c["sensitive"]] for c in table["columns"]))
            if table["indexes"]:
                grid(["Index", "Type", "Unique", "Ordered columns (prefix length)", "Est. cardinality"],
                     ([i["idx"], i["kind"], not i["non_unique"],
                       ", ".join(c["col"] + (f"({c['prefix_length']})" if c["prefix_length"] else "") for c in i["columns"]),
                       i["columns"][-1]["cardinality"]] for i in table["indexes"]))
            if "profile" in table:
                p = table["profile"]
                if "skipped" in p:
                    paragraph("Profile skipped: " + p["skipped"])
                else:
                    paragraph(f"Sample: {p['sampled']} rows.")
                    grid(["Column", "NULL rows", "Distinct non-null"], ([c["col"], c["nulls"], c["distinct_non_null"]] for c in p["columns"]))
    out.mkdir(parents=True, exist_ok=False)
    (out / "analysis.json").write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    (out / "report.md").write_text("\n".join(md), encoding="utf-8")
    (out / "report.html").write_text("\n".join(page) + "</body></html>", encoding="utf-8")
