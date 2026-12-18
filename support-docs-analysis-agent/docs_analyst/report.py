"""Generate all views from the same evidence IDs, preserving source order."""
import html
import json
import re
from collections import defaultdict
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter


def _sections(data: dict):
    rows = data["evidence"]
    reqs = [r for r in rows if r["kind"] == "Requirement"]
    areas = defaultdict(list)
    for r in reqs:
        areas[(r["document"], r["section"])].append(r)
    yield "Overview", ["Metric", "Value"], [
        ["Assessment", data["mode"]], ["Generated UTC", data["created_utc"]],
        ["Documents analysed", sum(d["status"] == "analysed" for d in data["documents"])],
        ["Requirement areas", len(areas)], ["Requirements with explicit scenario links", sum(bool(r["scenarios"]) for r in reqs)],
        *[[f"Coverage: {k}", v] for k, v in data["coverage"].items()],
        *[[k, v] for k, v in data["counts"].items()],
        ["Interpretation", "Categories are inferred. An acceptance criterion is not evidence of a passed test."],
        ["Candidate links", "Same-document word overlap only. Validate these separately; they do not count as coverage."],
    ]
    yield "Documents", ["ID", "Local source", "Status", "Blocks", "Limitations"], [
        [d.get("id", ""), d["source"], d["status"], d.get("blocks", 0), "; ".join(d.get("warnings", []))]
        for d in data["documents"]]
    if data["reviews"]:
        yield "AI assessment", ["Batch", "Assessment", "Modernisation and validation plan"], [
            [i, review["assessment"], review["migration"]] for i, review in enumerate(data["reviews"], 1)]
        yield "AI recommendations", ["Evidence", "Observation", "Recommendation", "Validation"], [
            [r["ref"], r["observation"], r["recommendation"], r["validation"]]
            for review in data["reviews"] for r in review["reviews"]]
    yield "Review queue", ["Finding", "Evidence", "Action"], [
        [f["kind"], ", ".join(f["evidence"]), f["detail"]] for f in data["findings"]]
    yield "Functional areas", ["Document", "Section", "Requirements", "Explicit criteria", "Linked scenarios", "Criteria not located"], [
        [doc, section, len(group), sum(r["coverage"] == "Explicit criterion" for r in group),
         sum(bool(r["scenarios"]) for r in group), sum(r["coverage"] == "Not located" for r in group)]
        for (doc, section), group in areas.items()]
    yield "Requirements", ["Evidence", "Reference", "Document", "Location", "Section", "Requirement", "Acceptance",
                           "Coverage", "Scenario links", "Candidates to verify", "All explicit links"], [
        [r["id"], r["reference"], r["document"], r["location"], r["section"], r["statement"], r["acceptance"],
         r["coverage"], ", ".join(r["scenarios"]), ", ".join(r["candidate_scenarios"]), ", ".join(r["links"])]
        for r in reqs]
    for title, kinds in (
        ("Scenarios", {"Scenario"}), ("Roles", {"Role"}), ("Workflows", {"Workflow"}),
        ("Rules", {"Rule"}), ("Decisions", {"Decision", "Assumption"}),
        ("Features and scope", {"Feature", "Exclusion", "Objective"}),
        ("Reports and continuity", {"Report", "Continuity"}), ("Context", {"Context", "Baseline", "Control"}),
    ):
        group = [[r["id"], r["kind"], r["reference"], r["document"], r["location"], r["section"],
                  r["statement"], r["acceptance"], ", ".join(r["links"])] for r in rows if r["kind"] in kinds]
        if group:
            yield title, ["Evidence", "Category", "Reference", "Document", "Location", "Section", "Statement", "Expected result", "Links"], group


def _md(value) -> str:
    return re.sub(r"([\\`*_\[\]|~#!])", r"\\\1", html.escape(" ".join(str(value).splitlines())))


def write_reports(out: Path, data: dict) -> None:
    title = "Support documentation assessment"
    book = Workbook()
    book.remove(book.worksheets[0])
    page = [f"""<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>{title}</title>
<style>body{{font:16px/1.5 Segoe UI,sans-serif;color:#18334e;margin:3% auto;width:94%;max-width:1500px}}
h1,h2{{border-bottom:3px solid #007d80}}section{{overflow:auto;max-height:75vh}}table{{width:100%;border-collapse:collapse}}
td,th{{padding:.5em;text-align:left;vertical-align:top;overflow-wrap:anywhere;min-width:5em}}
th{{background:#173450;color:white;position:sticky;top:0}}tr:nth-child(even){{background:#edf5f7}}
a{{color:#056875}}nav a{{display:inline-block;margin-right:1em}}tr:target{{background:#ffedb2}}
@media print{{section{{overflow:visible;max-height:none}}td,th{{min-width:0;font-size:8pt}}tr{{break-inside:avoid}}}}</style>
<body><h1>{title}</h1><p>Confidential | {data['mode']}</p>"""]
    md = [f"# {title}\n\nConfidential | {data['mode']}\n"]
    sections = list(_sections(data))
    page.append("<nav>" + "".join(f'<a href="#s{i}">{name}</a>' for i, (name, _, _) in enumerate(sections)) + "</nav>")
    for i, (name, columns, rows) in enumerate(sections):
        sheet = book.create_sheet(name)
        sheet.append(columns)
        sheet.freeze_panes = "B2"
        for col, c in enumerate(sheet[1], 1):
            c.font = Font(bold=True, color="FFFFFF")
            c.fill = PatternFill("solid", fgColor="173450")
            width = max([len(c.value), *(len(str(row[col-1])) for row in rows)])
            sheet.column_dimensions[get_column_letter(col)].width = max(14, min(65, width+3))
        md.extend([f"## {name}\n", "| " + " | ".join(columns) + " |", "|" + "---|" * len(columns)])
        page.append(f'<h2 id="s{i}">{name}</h2><section><table><thead><tr>' +
                    "".join(f"<th>{col}</th>" for col in columns) + "</tr></thead><tbody>")
        for n, row in enumerate(rows, 2):
            anchor = f' id="{row[0]}"' if columns[0] == "Evidence" and name != "AI recommendations" else ""
            page.append(f"<tr{anchor}>")
            md.append("| " + " | ".join(_md(value) for value in row) + " |")
            for j, value in enumerate(row, 1):
                cell = sheet.cell(n, j, value)
                if isinstance(value, str):
                    cell.data_type = "s"  # Document and AI text must never become an Excel formula.
                cell.alignment = Alignment(wrap_text=True, vertical="top")
                text = html.escape(str(value))
                if columns[j-1] in ("Evidence", "Links", "Scenario links", "All explicit links", "Candidates to verify"):
                    text = re.sub(r"\bE\d{5}\b", r'<a href="#\g<0>">\g<0></a>', text)
                page.append(f"<td>{text}</td>")
            page.append("</tr>")
        sheet.auto_filter.ref = sheet.dimensions
        page.append("</tbody></table></section>")
        md.append("")
    out.mkdir(parents=True, exist_ok=False)
    book.save(out / "traceability.xlsx")
    (out / "analysis.json").write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    (out / "report.md").write_text("\n".join(md), encoding="utf-8")
    (out / "report.html").write_text("\n".join(page) + "</body></html>", encoding="utf-8")
