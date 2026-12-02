"""Command line interface: ``endofmodel check | scan | list``."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from datetime import date

from . import __version__
from .core import Status, check
from .registry import get_registry
from .scan import gate, scan

_ICON = {"retired": "✖", "critical": "!", "warn": "~", "info": "·"}


def _status_dict(s) -> dict:
    return {
        "model": s.model,
        "status": s.status.value,
        "provider": s.provider,
        "deprecated_on": s.deprecated_on.isoformat() if s.deprecated_on else None,
        "retires_on": s.retires_on.isoformat() if s.retires_on else None,
        "days_left": s.days_left,
        "replacement": s.replacement,
        "redirects_to": s.redirects_to,
        "notice_url": s.notice_url,
    }


def cmd_check(args) -> int:
    results = [check(m, args.provider) for m in args.models]
    if args.json:
        print(json.dumps([_status_dict(r) for r in results], indent=2))
    else:
        for r in results:
            print(r.describe())
    bad = any(r.status in (Status.RETIRED, Status.REDIRECTED) for r in results)
    return 1 if bad else 0


def cmd_scan(args) -> int:
    findings = scan(args.path)
    failed = gate(findings, args.fail_under_days)
    if args.json:
        print(
            json.dumps(
                {
                    "failed": failed,
                    "findings": [
                        {
                            "path": f.path,
                            "line": f.line,
                            "column": f.column,
                            "severity": f.severity,
                            **_status_dict(f.status),
                        }
                        for f in findings
                    ],
                },
                indent=2,
            )
        )
    else:
        if not findings:
            print("No deprecated or retired model IDs found.")
        for f in findings:
            s = f.status
            when = (
                f"retires {s.retires_on} ({s.days_left}d)"
                if s.status is Status.DEPRECATED
                else f"{s.status.value} {s.retires_on or ''}".strip()
            )
            repl = f" -> {s.replacement}" if s.replacement else ""
            doc = " [docs]" if f.is_doc else ""
            print(f"{_icon(f)} {f.path}:{f.line}:{f.column}  {f.model}  {when}{repl}{doc}")
        if findings:
            counts: dict = {}
            for f in findings:
                counts[f.severity] = counts.get(f.severity, 0) + 1
            summary = ", ".join(f"{v} {k}" for k, v in counts.items())
            print(f"\n{len(findings)} finding(s): {summary}")
            if failed:
                print(
                    f"FAILED: retired models or models retiring within {args.fail_under_days} days."
                )
    return 1 if failed else 0


def _icon(f) -> str:
    return _ICON[f.severity]


def cmd_list(args) -> int:
    reg = get_registry()
    today = date.today()
    rows = []
    for e in reg.entries:
        if args.provider and e.provider != args.provider:
            continue
        days = (e.retires_on - today).days if e.retires_on else None
        if args.upcoming is not None and (days is None or days < 0 or days > args.upcoming):
            continue
        rows.append((e, days))
    rows.sort(key=lambda r: r[0].retires_on or date.max)
    if args.json:
        print(
            json.dumps(
                [
                    {
                        "provider": e.provider,
                        "ids": list(e.ids),
                        "retires_on": e.retires_on.isoformat() if e.retires_on else None,
                        "days_left": d,
                        "replacement": e.replacement,
                    }
                    for e, d in rows
                ],
                indent=2,
            )
        )
        return 0
    for e, d in rows:
        when = str(e.retires_on) if e.retires_on else "TBA"
        left = "" if d is None else (f"in {d}d" if d >= 0 else "retired")
        print(
            f"{e.provider:<10} {when:<11} {left:<9} {', '.join(e.ids)}"
            + (f"  -> {e.replacement}" if e.replacement else "")
        )
    snaps = sorted({(e.provider, e.snapshot_date) for e in reg.entries})
    print("\nRegistry snapshots: " + ", ".join(f"{p} {d}" for p, d in snaps), file=sys.stderr)
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="endofmodel",
        description="Know before your LLM model dies: check, scan and list model deprecations.",
    )
    p.add_argument("--version", action="version", version=f"endofmodel {__version__}")
    sub = p.add_subparsers(dest="command", required=True)

    c = sub.add_parser("check", help="look up one or more model IDs")
    c.add_argument("models", nargs="+")
    c.add_argument(
        "--provider",
        help="openai | anthropic | gemini | openrouter | ... (where you call the model)",
    )
    c.add_argument("--json", action="store_true")
    c.set_defaults(func=cmd_check)

    s = sub.add_parser("scan", help="scan a folder for deprecated/retired model IDs (CI gate)")
    s.add_argument("path", nargs="?", default=".")
    s.add_argument(
        "--fail-under-days",
        type=int,
        default=30,
        help="fail if a model retires within N days (default 30)",
    )
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_scan)

    ls = sub.add_parser("list", help="list registry entries")
    ls.add_argument("--provider")
    ls.add_argument("--upcoming", type=int, metavar="DAYS", help="only models retiring within DAYS")
    ls.add_argument("--json", action="store_true")
    ls.set_defaults(func=cmd_list)
    return p


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
