#!/usr/bin/env python3
"""Sync Claude model lifecycle dates from Anthropic's Models API into ``anthropic.json``.

``GET /v1/models?lifecycle[]=active&lifecycle[]=deprecated&lifecycle[]=retired`` lists every
model with its ``lifecycle`` stage, ``deprecated_at`` and ``retires_at``. It needs an API key
(``ANTHROPIC_API_KEY``, a repository secret for the sync job); users of endofmodel never do.

What it changes, and what it never does:

* A deprecated or retired model gets its ``deprecated_on`` / ``retires_on`` from the API.
  A model the data doesn't have yet is added. Hand-added fields (``replacement``, aliases,
  ``notes``) are kept: the API publishes no replacements.
* The ``active`` list gains new active models and loses models the API now lists as
  deprecated or retired. An ID is never dropped just because the API stopped listing it.
* Entries are never deleted.

Retired models with no ``retires_at`` and deprecated models whose date has passed are listed
in the report for a human, not guessed.

Standard library only.

Usage::

    python scripts/sync_anthropic.py                       # fetch + write anthropic.json
    python scripts/sync_anthropic.py --dry-run             # print the report only
    python scripts/sync_anthropic.py --input models.json   # use a saved API response
    python scripts/sync_anthropic.py --report report.md    # also write the report (PR body)
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

API_URL = "https://api.anthropic.com/v1/models"
API_VERSION = "2023-06-01"
NOTICE_URL = "https://platform.claude.com/docs/en/about-claude/model-deprecations"
DATA_FILE = (
    Path(__file__).resolve().parent.parent / "src" / "endofmodel" / "data" / "anthropic.json"
)


@dataclass
class Report:
    added: list = field(default_factory=list)  # (model_id, lifecycle, retires_on)
    updated: list = field(default_factory=list)  # (model_id, field, old, new)
    active_added: list = field(default_factory=list)
    active_removed: list = field(default_factory=list)
    attention: list = field(default_factory=list)  # (model_id, reason)

    @property
    def changed(self) -> bool:
        return bool(self.added or self.updated or self.active_added or self.active_removed)

    def markdown(self) -> str:
        out = ["## Anthropic (Models API)", ""]
        if not (self.changed or self.attention):
            return "\n".join(out + ["No changes.", ""])
        if self.added:
            out += ["### New deprecated or retired models", ""]
            out += [f"- `{m}`: {lc}, retires {r or 'no date'}" for m, lc, r in self.added]
            out.append("")
        if self.updated:
            out += ["### Dates changed", ""]
            out += [f"- `{m}` {f}: {a or 'none'} -> **{b}**" for m, f, a, b in self.updated]
            out.append("")
        if self.active_added or self.active_removed:
            out += ["### Active list", ""]
            out += [f"- added `{m}`" for m in self.active_added]
            out += [f"- removed `{m}` (now deprecated or retired)" for m in self.active_removed]
            out.append("")
        if self.attention:
            out += ["### Needs a human", ""]
            out += [f"- `{m}`: {why}" for m, why in self.attention]
            out.append("")
        out += [
            "Add a `replacement` for new entries from the "
            f"[deprecations page]({NOTICE_URL}); the API doesn't publish one.",
            "",
        ]
        return "\n".join(out)


def fetch_models(api_key: str, url: str = API_URL) -> list:
    """Every model, all lifecycle stages, following pagination."""
    models, after = [], None
    while True:
        query = [("lifecycle[]", s) for s in ("active", "deprecated", "retired")]
        query.append(("limit", "1000"))
        if after:
            query.append(("after_id", after))
        req = urllib.request.Request(
            f"{url}?{urllib.parse.urlencode(query)}",
            headers={
                "x-api-key": api_key,
                "anthropic-version": API_VERSION,
                "User-Agent": "endofmodel-sync",
            },
        )
        with urllib.request.urlopen(req, timeout=30) as resp:  # noqa: S310 (https URL)
            page = json.load(resp)
        models += page.get("data", [])
        if not page.get("has_more") or not page.get("last_id"):
            return models
        after = page["last_id"]


def _day(value: str | None) -> str | None:
    """RFC 3339 datetime -> ``YYYY-MM-DD``."""
    return value[:10] if value else None


def sync(doc: dict, models: list, today: date) -> Report:
    """Apply the API's lifecycle data to ``doc`` (the parsed ``anthropic.json``) in place."""
    report = Report()
    by_id = {i.lower(): e for e in doc["models"] for i in e["ids"]}
    active = list(doc.get("active", []))
    api_active, not_active = [], set()

    for m in sorted(models, key=lambda m: m.get("id", "")):
        mid = (m.get("id") or "").lower()
        lifecycle = m.get("lifecycle", "active")
        if not mid:
            continue
        if lifecycle == "active":
            api_active.append(mid)
            if mid in by_id:
                report.attention.append(
                    (mid, "the API lists it as active, but the data has a deprecation for it")
                )
            continue
        not_active.add(mid)
        deprecated, retires = _day(m.get("deprecated_at")), _day(m.get("retires_at"))
        entry = by_id.get(mid)
        if entry is None:
            entry = {"ids": [mid], "deprecated_on": deprecated, "retires_on": retires}
            entry["replacement"] = None
            doc["models"].append(entry)
            by_id[mid] = entry
            report.added.append((mid, lifecycle, retires))
        else:
            for key, new in (("deprecated_on", deprecated), ("retires_on", retires)):
                if new and entry.get(key) != new:
                    report.updated.append((mid, key, entry.get(key), new))
                    entry[key] = new
        if lifecycle == "retired" and not entry.get("retires_on"):
            report.attention.append((mid, "retired, but the API gives no retirement date"))
        if lifecycle == "deprecated" and retires and retires < today.isoformat():
            report.attention.append(
                (mid, f"still deprecated after its retirement date {retires} (overdue)")
            )

    for mid in api_active:
        if mid not in active and mid not in by_id:
            active.append(mid)
            report.active_added.append(mid)
    for mid in list(active):
        if mid in not_active:
            active.remove(mid)
            report.active_removed.append(mid)
    if "active" in doc or active:
        doc["active"] = sorted(active, key=str.lower)
    if report.changed:
        doc["snapshot_date"] = today.isoformat()
    return report


def dump(doc: dict) -> str:
    return json.dumps(doc, indent=2, ensure_ascii=False) + "\n"


def main(argv: list | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--input", type=Path, help="saved API response (a list or {'data': [...]})")
    ap.add_argument("--data-file", type=Path, default=DATA_FILE)
    ap.add_argument("--dry-run", action="store_true", help="don't write anthropic.json")
    ap.add_argument("--report", type=Path, help="also write the report to this file")
    args = ap.parse_args(argv)

    if args.input:
        raw = json.loads(args.input.read_text(encoding="utf-8"))
        models = raw["data"] if isinstance(raw, dict) else raw
    else:
        key = os.environ.get("ANTHROPIC_API_KEY")
        if not key:
            text = "## Anthropic (Models API)\n\nSkipped: no ANTHROPIC_API_KEY.\n"
            print(text)
            if args.report:
                args.report.write_text(text, encoding="utf-8")
            return 0
        try:
            models = fetch_models(key)
        except Exception as exc:  # one failing source must not stop the other syncs
            text = f"## Anthropic (Models API)\n\nSkipped: the API call failed ({exc}).\n"
            print(text)
            if args.report:
                args.report.write_text(text, encoding="utf-8")
            return 0

    doc = json.loads(args.data_file.read_text(encoding="utf-8"))
    report = sync(doc, models, date.today())
    if report.changed and not args.dry_run:
        args.data_file.write_text(dump(doc), encoding="utf-8")
    text = report.markdown()
    print(text)
    if args.report:
        args.report.write_text(text, encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
