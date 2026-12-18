import argparse
import getpass
import json
import os
import sys
import warnings
from datetime import datetime, timezone
from pathlib import Path

import pymysql

from . import AnalysisError
from .ai import Analyst
from .analysis import assess, model_facts
from .catalog import collect
from .connection import parse_connection
from .report import write_reports


def _secret() -> str:
    if value := os.getenv("DB_CONNECTION_STRING"):
        return value
    if not sys.stdin or not sys.stdin.isatty():
        raise AnalysisError("Set DB_CONNECTION_STRING for non-interactive use.")
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        return getpass.getpass("MySQL connection string (hidden): ")


def execute(path: Path, check: bool, profile: bool) -> None:
    config = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(config, dict) or not isinstance(config.get("ai"), dict):
        raise AnalysisError("An ai configuration block is required.")
    ai = Analyst(config["ai"])
    ca = path.parent / config["mysql_ca_file"] if config.get("mysql_ca_file") else None
    if ca and not ca.is_file():
        raise AnalysisError("mysql_ca_file does not exist; provide the DBA's PEM certificate chain.")
    fields = parse_connection(_secret())
    print("Checking MySQL TLS, read-only mode and catalog visibility...")
    data = collect(fields, ca, check=check, profile=profile)
    print(f"Read-only connection closed. {len(data['schemas'])} schema(s), "
          f"{sum(len(s['tables']) for s in data['schemas'])} visible table(s)/view(s).")
    if check:
        ai.review([{"id": "S1T1", "innodb": True, "primary_key": False, "types": {"int": 1}}])
        print("READY")
        return
    now = datetime.now(timezone.utc)
    data["created_utc"] = now.isoformat()
    data["findings"] = assess(data)
    facts = model_facts(data)
    data["ai_reviews"] = []
    for start in range(0, len(facts), 30):
        print(f"Azure OpenAI assessment: batch {start // 30 + 1} of {(len(facts) + 29) // 30}")
        data["ai_reviews"].append(ai.review(facts[start:start + 30]))
    out = path.parent / config.get("output_dir", "db-analysis-out") / now.strftime("%Y%m%dT%H%M%S%fZ")
    write_reports(out, data)
    print(f"Report: {out / 'report.html'}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="db-analyst", description="Read-only MySQL 5.7 analysis with Azure OpenAI/APIM.")
    commands = parser.add_subparsers(dest="command", required=True)
    for command in ("check", "run"):
        sub = commands.add_parser(command)
        sub.add_argument("--config", required=True, type=Path)
        if command == "run":
            sub.add_argument("--profile", action="store_true", help="Opt in to bounded local aggregate profiling.")
    args = parser.parse_args(argv)
    try:
        execute(args.config.resolve(), args.command == "check", getattr(args, "profile", False))
        return 0
    except AnalysisError as exc:
        message = str(exc)
    except pymysql.MySQLError as exc:
        code = exc.args[0] if exc.args and isinstance(exc.args[0], int) else "unknown"
        message = f"MySQL error {code}. Check TLS hostname/CA, network, grants and MySQL 5.7 compatibility."
    except (EOFError, getpass.GetPassWarning):
        message = "Cannot read a hidden credential. Use DB_CONNECTION_STRING in this session."
    except OSError as exc:
        message = f"{type(exc).__name__}: check certificate, configuration and output paths and permissions."
    except (ValueError, TypeError, AttributeError):
        message = "Invalid configuration, connection encoding or response. Check the template and server settings."
    print("NOT READY: " + message, file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
