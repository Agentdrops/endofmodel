"""Command line interface: ``endofmodel check | scan | list | update``."""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Sequence
from dataclasses import replace
from datetime import date

from . import __version__, remote
from .core import GONE, Status, check
from .registry import get_registry
from .report import to_github_annotations, to_sarif
from .scan import Finding, gate, scan, sort_findings

_ICON = {"retired": "✖", "critical": "!", "warn": "~", "unknown": "?", "info": "·"}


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
        "note": s.note,
    }


def cmd_check(args) -> int:
    results = [check(m, args.provider) for m in args.models]
    if args.json:
        print(json.dumps([_status_dict(r) for r in results], indent=2))
    else:
        for r in results:
            print(r.describe())
    bad = any(r.status in GONE for r in results)
    return 1 if bad else 0


def _display_path(root: str, finding_path: str) -> str:
    """Path relative to the current directory when possible, so editors, CI annotations and
    SARIF can find the file (``scan src`` reports ``src/app.py``, not ``app.py``)."""
    full = os.path.join(root, finding_path) if os.path.isdir(root) else finding_path
    full = os.path.normpath(full)
    try:
        rel = os.path.relpath(full)
    except ValueError:  # different drive on Windows
        return full
    return full if rel.startswith("..") else rel.replace(os.sep, "/")


def _scan_paths(paths: list) -> list[Finding]:
    findings: list[Finding] = []
    seen = set()
    for root in paths:
        for f in scan(root):
            f = replace(f, path=_display_path(root, f.path))
            key = (f.path, f.line, f.column)
            if key not in seen:
                seen.add(key)
                findings.append(f)
    return sort_findings(findings)


def cmd_scan(args) -> int:
    findings = _scan_paths(args.paths or ["."])
    failed = gate(findings, args.fail_under_days)
    fmt = "json" if args.json else args.format
    out = open(args.output, "w", encoding="utf-8") if args.output else sys.stdout
    try:
        _print_scan(fmt, findings, failed, args.fail_under_days, out)
    finally:
        if args.output:
            out.close()
    return 1 if failed else 0


def _print_scan(fmt: str, findings: list, failed: bool, days: int, out) -> None:
    def emit(text: str = "") -> None:
        print(text, file=out)

    if fmt == "sarif":
        emit(json.dumps(to_sarif(findings, days, __version__), indent=2))
    elif fmt == "github":
        for line in to_github_annotations(findings, days):
            emit(line)
        _print_text(findings, failed, days, emit)
    elif fmt == "json":
        emit(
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
        _print_text(findings, failed, days, emit)


def _print_text(findings: list, failed: bool, days: int, emit) -> None:
    if not findings:
        emit("No deprecated or retired model IDs found.")
        return
    for f in findings:
        s = f.status
        if s.status is Status.DEPRECATED and s.retires_on is None:
            when = (
                f"deprecated, no exact retirement date yet: {s.note}"
                if s.note
                else ("deprecated, no retirement date yet")
            )
        elif s.status is Status.DEPRECATED:
            when = f"retires {s.retires_on} ({s.days_left}d)"
        elif s.status is Status.UNKNOWN and s.note:
            when = f"unknown: {s.note}"
        elif s.status is Status.UNKNOWN:
            when = f"unknown: not on {s.provider}'s model lists (typo, or missing from our data?)"
        else:
            when = f"{s.status.value} {s.retires_on or ''}".strip()
        repl = f" -> {s.replacement}" if s.replacement else ""
        doc = " [docs]" if f.is_doc else ""
        emit(f"{_icon(f)} {f.path}:{f.line}:{f.column}  {f.model}  {when}{repl}{doc}")
    counts: dict = {}
    for f in findings:
        counts[f.severity] = counts.get(f.severity, 0) + 1
    summary = ", ".join(f"{v} {k}" for k, v in counts.items())
    emit(f"\n{len(findings)} finding(s): {summary}")
    if failed:
        emit(f"FAILED: retired models or models retiring within {days} days.")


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
    if reg.info:
        print(f"Using {reg.info.describe()}", file=sys.stderr)
    return 0


def cmd_update(args) -> int:
    if remote.offline():
        print(f"Downloads are off ({remote.ENV_OFFLINE} is set).", file=sys.stderr)
        return 1
    r = remote.refresh(force=True, timeout=args.timeout)
    if r.status == "updated":
        print(f"Updated to registry {r.data_version} (saved in {r.location}).")
    elif r.status == "current":
        print(f"Already up to date: registry {r.data_version}.")
    else:
        print(f"Update failed: {r.error}", file=sys.stderr)
        info = get_registry().info
        if info:
            print(f"Still using {info.describe()}.", file=sys.stderr)
        return 1
    info = get_registry().info
    if info and info.source == "bundled":
        print("The data bundled with this package is newer, so that is used instead.")
    return 0


def _prepare_data(args) -> None:
    """Fetch fresh data if due (unless --offline), and warn if the data in use is old."""
    if not getattr(args, "offline", False):
        remote.maybe_refresh()
    info = get_registry().info
    if info and info.is_stale:
        print(
            f"endofmodel: registry data is {info.age_days} days old; "
            "run `endofmodel update` (or upgrade the package) for the latest dates.",
            file=sys.stderr,
        )


class _VersionAction(argparse.Action):
    def __init__(self, option_strings, dest=argparse.SUPPRESS, **kwargs):
        super().__init__(option_strings, dest, nargs=0, default=argparse.SUPPRESS, **kwargs)

    def __call__(self, parser, namespace, values, option_string=None):
        info = get_registry().info
        extra = f", {info.describe()}" if info else ""
        print(f"endofmodel {__version__}{extra}")
        parser.exit()


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="endofmodel",
        description="Know before your LLM model dies: check, scan and list model deprecations.",
    )
    p.add_argument("--version", action=_VersionAction, help="show version and data version")
    sub = p.add_subparsers(dest="command", required=True)

    data = argparse.ArgumentParser(add_help=False)
    data.add_argument(
        "--offline",
        action="store_true",
        help="don't download fresh data; use the saved or bundled copy "
        f"(same as {remote.ENV_OFFLINE}=1)",
    )

    c = sub.add_parser("check", parents=[data], help="look up one or more model IDs")
    c.add_argument("models", nargs="+")
    c.add_argument(
        "--provider",
        help="openai | anthropic | gemini | openrouter | ... (where you call the model)",
    )
    c.add_argument("--json", action="store_true")
    c.set_defaults(func=cmd_check)

    s = sub.add_parser(
        "scan", parents=[data], help="scan files/folders for deprecated/retired model IDs (CI gate)"
    )
    s.add_argument("paths", nargs="*", metavar="PATH", help="files or folders (default: .)")
    s.add_argument(
        "--fail-under-days",
        type=int,
        default=30,
        help="fail if a model retires within N days (default 30)",
    )
    s.add_argument(
        "--format",
        choices=["text", "json", "sarif", "github"],
        default="text",
        help="text (default), json, sarif (GitHub code scanning etc.), "
        "github (workflow annotations on the PR diff, plus the text report)",
    )
    s.add_argument("--json", action="store_true", help="same as --format json")
    s.add_argument("-o", "--output", metavar="FILE", help="write the report to FILE")
    s.set_defaults(func=cmd_scan)

    ls = sub.add_parser("list", parents=[data], help="list registry entries")
    ls.add_argument("--provider")
    ls.add_argument("--upcoming", type=int, metavar="DAYS", help="only models retiring within DAYS")
    ls.add_argument("--json", action="store_true")
    ls.set_defaults(func=cmd_list)

    u = sub.add_parser("update", help="download the latest deprecation data now")
    u.add_argument(
        "--timeout", type=float, default=10.0, help="network timeout in seconds (default 10)"
    )
    u.set_defaults(func=cmd_update)
    return p


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command in ("check", "scan", "list"):
        _prepare_data(args)
    return args.func(args)


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
