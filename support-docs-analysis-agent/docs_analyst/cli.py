import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from db_analyst import AnalysisError

from .analysis import DocsAnalyst, analyse, batches
from .readers import discover
from .report import write_reports


def execute(command: str, source: Path, config: Path | None) -> None:
    if config is None and getattr(sys, "frozen", False):
        template = Path(sys.executable).parent.parent / "config" / "docs-analysis.json"
        if template.is_file():
            config = template
    settings = json.loads(config.read_text(encoding="utf-8-sig")) if config else {}
    if not isinstance(settings, dict) or not isinstance(settings.get("ai", {}), dict):
        raise AnalysisError("Invalid configuration. Use the docs-analysis template.")
    base = config.resolve().parent if config else Path.cwd()
    output = (base / settings.get("output_dir", "docs-analysis-out")).resolve()
    if source.is_symlink() or source.is_junction():
        raise AnalysisError("Use the original file or directory, not a link.")
    source = source.resolve()
    if output.is_relative_to(source):
        raise AnalysisError("The output directory must be outside the input tree.")
    data = analyse(*discover(source))
    groups = batches(data)
    print(f"{len(data['evidence'])} evidence items; {data['counts'].get('Requirement', 0)} requirements; "
          f"{len(groups)} AI batch(es).")
    for doc in data["documents"]:
        if doc["status"] != "analysed" or doc.get("warnings"):
            print(f"WARN {doc.get('id', '-')}: {doc['status']} {' '.join(doc.get('warnings', []))}", file=sys.stderr)
    data["reviews"] = []
    if command == "preview":
        data["mode"] = "Local preview - no AI review or network calls"
        data["preview_batches"] = groups
    else:
        client = DocsAnalyst(settings.get("ai", {}))
        if command == "check":
            client.review([dict(id="E00001", kind="Requirement", statement="An operator must be able to print a receipt.")])
            print("READY")
            return
        data["mode"] = "AI assessment - validate hypotheses with business owners"
        for n, group in enumerate(groups, 1):
            print(f"Reviewing sanitised batch {n} of {len(groups)}...")
            data["reviews"].append(client.review(group))
    now = datetime.now(timezone.utc)
    data["created_utc"] = now.isoformat()
    out = output / (command + "-" + now.strftime("%Y%m%dT%H%M%S%fZ"))
    write_reports(out, data)
    print(f"Report: {out / 'report.html'}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="docs-analyst", description="Read-only support documentation and requirements analysis.")
    parser.add_argument("command", choices=("preview", "check", "run"), help="Local preview, synthetic model check or full AI review.")
    parser.add_argument("source", type=Path, help="DOCX, text PDF, TXT, Markdown or a directory of documents")
    parser.add_argument("--config", type=Path, help="Azure OpenAI/APIM and output configuration")
    args = parser.parse_args(argv)
    try:
        execute(args.command, args.source, args.config)
        return 0
    except AnalysisError as exc:
        message = str(exc)
    except OSError as exc:
        message = f"{type(exc).__name__}: check document access, configuration and output permissions."
    except (ValueError, TypeError, AttributeError):
        message = "Invalid configuration, document encoding or response. Check the template and input formats."
    print("NOT READY: " + message, file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
