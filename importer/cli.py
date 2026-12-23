from __future__ import annotations

import argparse
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from importer.engine import run_import


def parse_date(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="importer",
        description="Import a PromptLayer .zip export into the local Rescue database.",
    )
    parser.add_argument("export", type=Path, help="Path to the PromptLayer .zip archive or extracted folder")
    parser.add_argument("--dry-run", action="store_true", help="Read the export and print a summary without writing")
    parser.add_argument(
        "--only",
        help="Comma-separated sections to import: prompts,datasets,logs (default: all)",
    )
    parser.add_argument("--since", type=parse_date, help="Import request logs on or after this date (YYYY-MM-DD)")
    parser.add_argument("--workspace", help="Import a single PromptLayer workspace id")
    parser.add_argument("--limit", type=int, help="Cap the number of imported request logs")
    return parser


def main(argv: Optional[list[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        report = run_import(
            export_path=args.export,
            dry_run=args.dry_run,
            only=args.only,
            since=args.since,
            workspace=args.workspace,
            limit=args.limit,
        )
    except Exception as exc:
        print(f"Import failed: {exc}", file=sys.stderr)
        return 1
    print(report.render())
    return 0
