#!/usr/bin/env python3
"""Safety rules for automatic registry updates.

Compares two folders of data files, the base data (``--base-dir``, for example the data on
``main``) and the new data (``--data-dir``, by default ``src/endofmodel/data``), and lists the
changes a human must confirm before they merge. A bot sync that trips any rule opens its PR
as a draft, marked HOLD.

Rules (any one holds the update):

* **A model disappeared.** An ID in the base data is missing now. Sync scripts never
  delete, so this means a bug, a bad source page, or a hand edit that needs a look:
  ``check()`` would start calling a retired model active.
* **A retirement date moved earlier.** Providers extend dates; they rarely pull them in.
  An earlier date can fail users' builds sooner than the provider said.
* **A provider shrank.** Its number of entries dropped (a sharp drop usually means the
  source page failed to parse).
* **A data file was removed.**
* **An ``active`` list dropped sharply.** More than ``MAX_ACTIVE_DROP`` of a provider's
  listed models (Anthropic's active models, OpenRouter's model list) vanished at once.

Standard library only. Plain folders in, report out: getting the base folder (for example a
copy of the data before the sync ran) is the caller's job.

Usage::

    python scripts/data_guard.py --base-dir /tmp/base-data                    # compare
    python scripts/data_guard.py --base-dir /tmp/base-data --report guard.md  # also write it
    python scripts/data_guard.py --base-dir /tmp/base-data --github-output    # hold=true|false

Exit code 0 either way; 1 only with ``--strict`` when an update is held.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "src" / "endofmodel" / "data"
NOT_DATA = {"schema.json"}
MAX_ACTIVE_DROP = 0.10


@dataclass
class Findings:
    disappeared: list = field(default_factory=list)  # (provider, model_id)
    earlier: list = field(default_factory=list)  # (provider, model_id, old, new)
    shrank: list = field(default_factory=list)  # (provider, old_count, new_count)
    removed_files: list = field(default_factory=list)  # file names
    active_dropped: list = field(default_factory=list)  # (provider, old_count, new_count)

    @property
    def hold(self) -> bool:
        return bool(
            self.disappeared
            or self.earlier
            or self.shrank
            or self.removed_files
            or self.active_dropped
        )

    def markdown(self) -> str:
        if not self.hold:
            return "## Safety checks\n\nAll passed: no model disappeared, no date moved earlier.\n"
        out = [
            "## HOLD: safety checks need a human",
            "",
            "Confirm each change below against the official page before merging.",
            "",
        ]
        if self.removed_files:
            out += ["### Data files removed", ""]
            out += [f"- `{f}`" for f in self.removed_files] + [""]
        if self.active_dropped:
            out += ["### Active model lists that dropped sharply", ""]
            out += [f"- **{p}**: {a} -> {b} models" for p, a, b in self.active_dropped] + [""]
        if self.shrank:
            out += ["### Providers with fewer entries", ""]
            out += [f"- **{p}**: {a} -> {b} entries" for p, a, b in self.shrank] + [""]
        if self.disappeared:
            out += ["### Model IDs that disappeared", ""]
            out += [f"- `{m}` ({p})" for p, m in self.disappeared] + [""]
        if self.earlier:
            out += ["### Retirement dates moved earlier", ""]
            out += [f"- `{m}` ({p}): {a} -> **{b}**" for p, m, a, b in self.earlier] + [""]
        return "\n".join(out)


def _dir_files(data_dir: Path) -> dict:
    return {
        p.name: json.loads(p.read_text(encoding="utf-8"))
        for p in sorted(data_dir.glob("*.json"))
        if p.name not in NOT_DATA
    }


def _index(doc: dict) -> dict:
    """``{model_id: retires_on}`` for every ID of every entry."""
    return {i.lower(): e.get("retires_on") for e in doc.get("models", []) for i in e["ids"]}


def compare(before: dict, after: dict) -> Findings:
    """Apply the rules to two ``{file name: data}`` snapshots."""
    f = Findings()
    for name, old in sorted(before.items()):
        new = after.get(name)
        if new is None:
            f.removed_files.append(name)
            continue
        provider = old.get("provider", name.removesuffix(".json"))
        a, b = len(old.get("models", [])), len(new.get("models", []))
        if b < a:
            f.shrank.append((provider, a, b))
        old_active, new_active = set(old.get("active", [])), set(new.get("active", []))
        if old_active and len(old_active - new_active) > MAX_ACTIVE_DROP * len(old_active):
            f.active_dropped.append((provider, len(old_active), len(new_active)))
        old_ids, new_ids = _index(old), _index(new)
        for mid, old_date in sorted(old_ids.items()):
            if mid not in new_ids:
                f.disappeared.append((provider, mid))
                continue
            new_date = new_ids[mid]
            if old_date and new_date and new_date < old_date:
                f.earlier.append((provider, mid, old_date, new_date))
    return f


def main(argv: list | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument(
        "--base-dir",
        type=Path,
        required=True,
        help="folder with the data files to compare against (the data before the change)",
    )
    ap.add_argument(
        "--data-dir", type=Path, default=DATA_DIR, help="folder with the new data files"
    )
    ap.add_argument("--report", type=Path, help="also write the report to this file")
    ap.add_argument("--github-output", action="store_true", help="set hold=true|false")
    ap.add_argument("--strict", action="store_true", help="exit 1 when an update is held")
    args = ap.parse_args(argv)

    if not args.base_dir.is_dir():
        ap.error(f"--base-dir {args.base_dir} is not a folder")
    findings = compare(_dir_files(args.base_dir), _dir_files(args.data_dir))
    text = findings.markdown()
    print(text)
    if args.report:
        args.report.write_text(text, encoding="utf-8")
    if args.github_output and os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as out:
            out.write(f"hold={'true' if findings.hold else 'false'}\n")
    return 1 if (args.strict and findings.hold) else 0


if __name__ == "__main__":
    sys.exit(main())
