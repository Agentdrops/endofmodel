#!/usr/bin/env python3
"""Write the top of the sync PR's description, and remember what a person was asked to check.

Every step of the daily sync writes a ``--review-out`` JSON file with two lists:

* ``changes``: dates (and other fields) it wrote into the data, for every provider: from
  the official deprecation pages and from OpenRouter. These merge with the PR.
* ``items``: findings no script may settle, for every provider: an official page that lists
  several dates for a model, names a model we don't have, or shows a new or removed date;
  OpenRouter disagreeing with a hand-curated file or dropping a date; a cross-check feed
  (deprecations.info, LiteLLM, models.dev) with a different date.

Each row links to its source, and to the page endofmodel's own date comes from. The findings
are kept in ``.github/state/needs-review.json``, a file the sync PR commits:

* A finding that is not in the file yet is **new**: the file changes, so a PR is opened
  even when no data changed, and ``review=true`` keeps it from merging itself and asks the
  maintainer for a review. Merging it marks the findings as seen; they don't raise another
  PR while unchanged.
* A finding that went away is dropped from the file quietly: that alone needs no review.
* ``checked`` names the checks that ran. A check that couldn't run (a page or feed failed
  to load) keeps its stored findings, so they don't come back as new the next day.

Usage::

    python -m scripts.checks.review pages.json openrouter.json watch.json crosscheck.json \\
        --report review.md --github-output
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from scripts.common import DATA_DIR, STATE_DIR, write_github_output

STATE = STATE_DIR / "needs-review.json"
# What makes a finding the same. ``scope`` (a page's URL, for page-watch findings) keeps
# apart findings nothing else tells apart, such as one date that appeared on two pages.
FIELDS = ("check", "provider", "model", "ours", "theirs", "scope")
CHANGE_FIELDS = ("source", "provider", "model", "field", "old", "new", "url")


def _key(item: dict) -> tuple:
    return tuple(item.get(f) or "" for f in FIELDS)


def _named(item) -> bool:
    """Whether ``item`` is a finding that names its model. One that doesn't is never
    reported or stored, whichever step wrote it and whenever: the PR shows no row with an
    empty model."""
    return isinstance(item, dict) and bool(str(item.get("model") or "").strip())


def load(paths: list) -> tuple:
    """``(items, changes, checked)`` from the given files. A missing or unreadable file (its
    step failed) adds nothing."""
    docs = []
    for path in paths:
        try:
            docs.append(json.loads(Path(path).read_text(encoding="utf-8")))
        except (OSError, ValueError):
            continue
    return load_from_docs(docs)


def load_from_docs(docs: list) -> tuple:
    """``(items, changes, checked)`` from the steps' ``--review-out`` documents. Items are
    deduplicated and sorted; one that names no model is left out."""
    found, changes, checked = {}, [], set()
    for doc in docs:
        if not isinstance(doc, dict):
            continue
        checked.update(c for c in doc.get("checked", []) if isinstance(c, str))
        for item in doc.get("items", []):
            if _named(item):
                clean = {f: item.get(f) for f in (*FIELDS, "url")}
                if not clean["scope"]:
                    del clean["scope"]
                found[_key(clean)] = clean
        changes += [
            {f: c.get(f) for f in CHANGE_FIELDS}
            for c in doc.get("changes", [])
            if isinstance(c, dict)
        ]
    return [found[k] for k in sorted(found)], changes, checked


def _covered(item: dict, checked: set) -> bool:
    """Whether the check that produced ``item`` ran: for every page (``check``) or for the
    item's own page (``check @ scope``)."""
    check = item.get("check")
    return check in checked or f"{check} @ {item.get('scope')}" in checked


def update(items: list, state: Path = STATE, checked: set | None = None) -> list:
    """Store ``items`` in ``state`` and return the ones it didn't have before. Stored
    findings of a check that didn't run (see ``_covered``) are kept as they were;
    ``None`` means every check ran."""
    old = []
    if state.exists():
        try:
            doc = json.loads(state.read_text(encoding="utf-8"))
            # Not the ones stored without a model (the page watch used to write them):
            # kept below when their check couldn't run, they would stay in the file.
            old = [i for i in doc.get("items", []) if _named(i)]
        except (ValueError, AttributeError):
            old = []
    before = {_key(i) for i in old}
    new = [i for i in items if _key(i) not in before]
    if checked is not None:
        kept = {_key(i): i for i in old if not _covered(i, checked)}
        kept.update({_key(i): i for i in items})
        items = [kept[k] for k in sorted(kept)]
    state.parent.mkdir(parents=True, exist_ok=True)
    state.write_text(json.dumps({"items": items}, indent=2) + "\n", encoding="utf-8")
    return new


class Sources:
    """Where endofmodel's own date for a model comes from: the entry's ``notice_url``, else
    its data file's ``source_url``."""

    def __init__(self, data_dir: Path = DATA_DIR):
        self.data_dir = data_dir
        self._docs: dict = {}

    def _doc(self, provider: str) -> dict:
        if provider not in self._docs:
            path = self.data_dir / f"{provider}.json"
            try:
                self._docs[provider] = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                self._docs[provider] = {}
        return self._docs[provider]

    def url(self, provider: str, model: str) -> str | None:
        doc = self._doc(provider)
        if not isinstance(doc, dict):
            return None
        wanted = {model.lower()}
        if "/" in model:
            wanted.add(model.split("/", 1)[1].lower())  # openai/gpt-4o -> gpt-4o
        for e in doc.get("models", []):
            if wanted & {i.lower() for i in e.get("ids", [])}:
                return e.get("notice_url") or doc.get("source_url")
        return doc.get("source_url")


def _link(text: str, url: str | None) -> str:
    """``text`` linked to ``url``, unless it's no page a person can open (a feed can give an
    API template such as ``.../subscriptions/{subscriptionId}/...``)."""
    ok = url and url.startswith(("https://", "http://")) and not any(c in url for c in "{} ")
    return f"[{text}]({url})" if ok else text


def markdown(new: list, changes: list, seen: int, sources: Sources) -> str:
    if not (new or changes):
        return ""
    out = ["## What this sync found", ""]
    if changes:
        out.append(
            f"- **{len(changes)} change{'s' * (len(changes) != 1)} to the data**, taken from "
            "the provider's official page or from OpenRouter. Each row links to its source."
        )
    if new:
        out.append(
            f"- **{len(new)} new finding{'s' * (len(new) != 1)} for you to check.** "
            "This PR won't merge itself."
        )
    else:
        out.append(
            "- Nothing new for you to check: unless a safety rule holds it (HOLD), this PR "
            "merges itself once the tests pass."
        )
    if seen:
        out.append(
            f"- {seen} finding{'s' * (seen != 1)} you already saw "
            "(`.github/state/needs-review.json`) are left out."
        )
    out.append("")
    if changes:
        out += [
            "### Changes in this PR",
            "",
            "| Provider | Model | Field | Was | Now | Source |",
            "|---|---|---|---|---|---|",
        ]
        for c in changes:
            url = c["url"] or sources.url(c["provider"], c["model"])
            out.append(
                f"| {c['provider']} | `{c['model']}` | {c['field']} | {c['old'] or 'none'} "
                f"| **{c['new'] or 'removed'}** | {_link(c['source'], url)} |"
            )
        out.append("")
    if new:
        out += [
            "### Needs your review",
            "",
            "Open both links. Where the official page shows endofmodel is wrong, fix the data "
            "file in a separate PR to `main`. Don't commit to this PR's branch: every sync "
            "rebuilds it from `main`, so commits there are lost. Then merge this PR: that "
            "marks these findings as seen, and they won't raise another PR until they change.",
            "",
            "| Finding | Provider | Model | endofmodel says | Other source says |",
            "|---|---|---|---|---|",
        ]
        for i in new:
            ours = _link(i["ours"] or "no date", sources.url(i["provider"], i["model"]))
            theirs = _link(i["theirs"] or "no date", i.get("url"))
            out.append(f"| {i['check']} | {i['provider']} | `{i['model']}` | {ours} | {theirs} |")
        out.append("")
    return "\n".join(out)


def main(argv: list | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("inputs", nargs="*", type=Path, help="--review-out files of the steps")
    ap.add_argument("--state", type=Path, default=STATE)
    ap.add_argument("--data-dir", type=Path, default=DATA_DIR)
    ap.add_argument("--report", type=Path, help="write the summary here (top of the PR body)")
    ap.add_argument(
        "--github-output",
        action="store_true",
        help="write review=true|false to $GITHUB_OUTPUT (true when anything is new)",
    )
    args = ap.parse_args(argv)

    items, changes, checked = load(args.inputs)
    new = update(items, args.state, checked)
    text = markdown(new, changes, len(items) - len(new), Sources(args.data_dir))
    print(text or "No changes, nothing new to review.")
    if args.report:
        args.report.write_text(text, encoding="utf-8")
    if args.github_output:
        write_github_output(bool(new), "review")
    return 0


if __name__ == "__main__":
    sys.exit(main())
