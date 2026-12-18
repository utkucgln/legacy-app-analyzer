import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from db_analyst import AnalysisError

from .analysis import LogAnalyst, model_facts
from .discovery import Scan
from .report import write_reports


def execute(directory: Path, config: Path | None, check: bool) -> None:
    root = directory.resolve()
    if not root.is_dir():
        raise AnalysisError("Provide a readable application log directory.")
    if config is None and getattr(sys, "frozen", False):
        template = Path(sys.executable).parent.parent / "config" / "log-analysis.json"
        if template.is_file():
            config = template
    settings = json.loads(config.read_text(encoding="utf-8-sig")) if config else {}
    if not isinstance(settings, dict) or not isinstance(settings.get("ai", {}), dict):
        raise AnalysisError("Invalid configuration. Use the log-analysis template.")
    base = config.resolve().parent if config else Path.cwd()
    output = (base / settings.get("output_dir", "log-analysis-out")).resolve()
    if output.is_relative_to(root):
        raise AnalysisError("Choose an output directory outside the log tree. Inputs must remain read-only.")
    ai = LogAnalyst(settings.get("ai", {}))
    print("Discovering and reading logs locally...")
    data = Scan(root).run()
    print(f"{data['events']} events; {data['analysed']} unique sources, {data['duplicates']} duplicates, "
          f"{data['skipped']} skipped.")
    for warning in data["limits"]:
        print("WARN: " + warning, file=sys.stderr)
    if check:
        ai.review([{"id": "TOTAL", "events": 10, "levels": {"ERROR": 2, "INFO": 8}, "signals": {"timeout": 2}}])
        print("READY")
        return
    print("Reviewing aggregate evidence with Azure OpenAI/APIM...")
    data["ai_review"] = ai.review(model_facts(data))
    now = datetime.now(timezone.utc)
    data["created_utc"] = now.isoformat()
    out = output / now.strftime("%Y%m%dT%H%M%S%fZ")
    write_reports(out, data)
    print(f"Report: {out / 'report.html'}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="log-analyst", description="Read-only recursive application log analysis.")
    parser.add_argument("command", choices=("check", "run"))
    parser.add_argument("directory", type=Path, help="Root of the log tree, including rotations and archives.")
    parser.add_argument("--config", type=Path, help="Azure OpenAI/APIM and output configuration.")
    args = parser.parse_args(argv)
    try:
        execute(args.directory, args.config, args.command == "check")
        return 0
    except AnalysisError as exc:
        message = str(exc)
    except OSError as exc:
        message = f"{type(exc).__name__}: check input, configuration and output permissions."
    except (ValueError, TypeError, AttributeError):
        message = "Invalid analysis configuration or encoding. Check the config template and deployment."
    print("NOT READY: " + message, file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
