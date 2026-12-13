#!/usr/bin/env python3
"""Remember what the daily sync asked a person to check, and flag what is new.

The OpenRouter sync and the cross-checks list findings that no script may settle on its own
(an OpenRouter date a hand-curated file disagrees with, a feed with a different date, ...).
Without a data change they would only reach the job summary, which nobody reads. This script
writes them all to ``.github/state/needs-review.json``, a file the sync PR commits:

* A finding that is not in the file yet is **new**: the file changes, so a PR is opened, and
  ``review=true`` keeps it from merging itself and asks the maintainer for a review.
  Merging that PR marks the findings as seen; they don't raise another PR while unchanged.
* A finding that went away is dropped from the file quietly: that alone needs no review.

Usage::

    python -m scripts.checks.review openrouter.json crosscheck.json \\
        --report review.md --github-output
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from scripts.common import STATE_DIR, write_github_output

STATE = STATE_DIR / "needs-review.json"
FIELDS = ("check", "provider", "model", "ours", "theirs")


def _key(item: dict) -> tuple:
    return tuple(item.get(f) or "" for f in FIELDS)


def load_items(paths: list) -> tuple:
    """``(items, checked)``: every finding in the given files, deduplicated and sorted, and
    the checks that ran. A missing or unreadable file (its step failed) adds neither."""
    found, checked = {}, set()
    for path in paths:
        try:
            doc = json.loads(Path(path).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(doc, dict):
            continue
        checked.update(c for c in doc.get("checked", []) if isinstance(c, str))
        for item in doc.get("items", []):
            if isinstance(item, dict):
                clean = {f: item.get(f) for f in FIELDS}
                found[_key(clean)] = clean
    return [found[k] for k in sorted(found)], checked


def update(items: list, state: Path = STATE, checked: set | None = None) -> list:
    """Store ``items`` in ``state`` and return the ones it didn't have before. Stored
    findings of a check not in ``checked`` (it couldn't run) are kept as they were;
    ``None`` means every check ran."""
    old = []
    if state.exists():
        try:
            doc = json.loads(state.read_text(encoding="utf-8"))
            old = [i for i in doc.get("items", []) if isinstance(i, dict)]
        except (ValueError, AttributeError):
            old = []
    before = {_key(i) for i in old}
    new = [i for i in items if _key(i) not in before]
    if checked is not None:
        kept = {_key(i): i for i in old if i.get("check") not in checked}
        kept.update({_key(i): i for i in items})
        items = [kept[k] for k in sorted(kept)]
    state.parent.mkdir(parents=True, exist_ok=True)
    state.write_text(json.dumps({"items": items}, indent=2) + "\n", encoding="utf-8")
    return new


def markdown(new: list) -> str:
    if not new:
        return ""
    out = [
        f"## Needs your review: {len(new)} new finding{'s' * (len(new) != 1)}",
        "",
        "This PR won't merge itself. Check each row against the provider's official "
        "deprecation page and fix the data file on this branch where we are wrong. Merging "
        "marks these as seen: they won't raise another PR until they change.",
        "",
        "| Check | Provider | Model | endofmodel | Other source |",
        "|---|---|---|---|---|",
    ]
    out += [
        f"| {i['check']} | {i['provider']} | `{i['model']}` | {i['ours'] or 'none'} "
        f"| {i['theirs'] or 'none'} |"
        for i in new
    ]
    return "\n".join(out + [""])


def main(argv: list | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("inputs", nargs="*", type=Path, help="--review-out files of the checks")
    ap.add_argument("--state", type=Path, default=STATE)
    ap.add_argument("--report", type=Path, help="write the new findings here (PR body)")
    ap.add_argument(
        "--github-output",
        action="store_true",
        help="write review=true|false to $GITHUB_OUTPUT (true when anything is new)",
    )
    args = ap.parse_args(argv)

    items, checked = load_items(args.inputs)
    new = update(items, args.state, checked)
    text = markdown(new)
    print(text or "Nothing new to review.")
    if args.report:
        args.report.write_text(text, encoding="utf-8")
    if args.github_output:
        write_github_output(bool(new), "review")
    return 0


if __name__ == "__main__":
    sys.exit(main())
