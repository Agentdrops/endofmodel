#!/usr/bin/env python3
"""Sync model retirement dates from each provider's official deprecation page. No API keys.

For every page in ``WRITE`` (pages with real tables), this reads each row's model ID,
retirement date, deprecation date and replacement (``scripts/sources/tables.py``) and updates the
provider's data file the way ``scripts/sync/openrouter.py`` does for OpenRouter:

* **New model** with a retirement date: added, with ``notice_url`` set to the page.
* **Known model** whose retirement date on the page differs: ``retires_on`` updated. An
  empty ``deprecated_on`` or ``replacement`` is filled in. Hand-written fields stay.
* Nothing is ever deleted.

Safety, on top of ``scripts/checks/guard.py`` (which holds the PR when a date moves earlier):

* A model the page lists twice with different dates is left alone and reported, unless the
  page sets dates by region (Bedrock), where the earliest one counts.
* If the page disagrees with our data on more than 20% of the models we already have (once
  at least ``MIN_COMPARED`` are compared), its layout has probably changed: **that page writes
  nothing** and the PR is held. So is a page with no deprecation table left, and a page
  that would add ``MIN_COMPARED`` or more models while sharing fewer than ``MIN_COMPARED``
  with our data: with so little overlap, a changed layout can't be told from news.
* Pages that also list current models (Vertex's model versions, Azure's schedule) only add a
  model once its retirement is within ``ADD_WITHIN_DAYS``; rows marked "Active" never count.

Changelog pages written as prose (Fireworks, Perplexity, xAI, DeepSeek) are not read here;
``scripts/sources/watch.py`` reports what changes on them.

Usage::

    python -m scripts.sync.pages --dry-run             # show what would change
    python -m scripts.sync.pages --report pages-sync.md --github-output
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

from endofmodel.platforms import bedrock_id, vertex_id
from scripts.common import DATA_DIR, dump, write_github_output
from scripts.sources.tables import records
from scripts.sources.watch import fetch

ADD_WITHIN_DAYS = 120
MAX_DISAGREE = 0.20
MIN_COMPARED = 5

# page -> (provider, fetched suffix, options). The suffix picks the site's Markdown copy
# (".md"); "" reads the HTML. Google Cloud's Markdown copies lag their HTML by days (Dec 2026:
# rows and dates missing), so the Vertex pages are read as HTML. Options:
#   regional     the page gives dates per region: a model's earliest date counts
#   join_version the ID is "<model>-<version>" (Azure), and a row without a version is skipped
#   lists_active the page lists current models too: add a model only when it retires soon
WRITE = {
    "https://developers.openai.com/api/docs/deprecations": ("openai", ".md", {}),
    "https://platform.claude.com/docs/en/about-claude/model-deprecations": ("anthropic", ".md", {}),
    "https://ai.google.dev/gemini-api/docs/deprecations": ("gemini", ".md.txt", {}),
    "https://docs.cloud.google.com/gemini/platform/models/model-versions": (
        "vertex",
        "",
        {"lists_active": True},
    ),
    "https://docs.cloud.google.com/gemini-enterprise-agent-platform/models/deprecations/"
    "open-models": ("vertex", "", {}),
    "https://docs.aws.amazon.com/bedrock/latest/userguide/model-lifecycle-legacy.html": (
        "bedrock",
        ".md",
        {"regional": True},
    ),
    "https://learn.microsoft.com/en-us/azure/foundry/openai/concepts/model-retirement-schedule": (
        "azure",
        "",
        {"join_version": True, "lists_active": True},
    ),
    "https://learn.microsoft.com/en-us/azure/foundry/openai/concepts/retired-models": (
        "azure",
        "",
        {"join_version": True},
    ),
    "https://docs.mistral.ai/models": ("mistral", "", {}),
    "https://console.groq.com/docs/deprecations": ("groq", ".md", {}),
    "https://docs.together.ai/docs/deprecations": ("together", ".md", {}),
    "https://docs.cohere.com/docs/deprecations": ("cohere", ".md", {}),
    "https://docs.ai21.com/docs/jamba-foundation-models": ("ai21", ".md", {}),
}


def plausible(provider: str, model_id: str) -> bool:
    """Not an alias that moves (``*-latest``) and, on Bedrock, shaped like a Bedrock model ID."""
    if model_id == "latest" or model_id.endswith("-latest"):
        return False
    if provider == "bedrock":
        return bedrock_id(model_id) is not None
    return True


def canonical(provider: str, model_id: str) -> str:
    """The ID as our data files write it."""
    model_id = model_id.lower()
    if provider == "bedrock":
        return bedrock_id(model_id) or model_id
    if provider == "vertex":
        return (vertex_id(model_id, "vertex") or (model_id,))[0]
    return model_id


@dataclass
class Found:
    ids: list
    retires: set = field(default_factory=set)
    deprecated: set = field(default_factory=set)
    replacements: set = field(default_factory=set)
    statuses: set = field(default_factory=set)
    bare: str | None = None  # Azure: the model name without its version


def collect(text: str, provider: str, opts: dict) -> dict:
    """Page rows grouped by model: ``{first id: Found}``."""
    found: dict = {}
    for r in records(text, join_version=opts.get("join_version", False)):
        ids = [canonical(provider, i) for i in r.ids if plausible(provider, i)]
        bare = None
        if opts.get("join_version"):
            # records() gives "<model>-<version>" IDs then the bare model, for one model only.
            if len(ids) < 2 or not ids[0].startswith(ids[-1] + "-"):
                continue  # no version, or several models in one cell: can't tell which
            bare = ids.pop()
        for model_id in ids:
            f = found.setdefault(model_id, Found(ids=[model_id], bare=bare))
            if r.retires_on:
                f.retires.add(r.retires_on)
            if r.deprecated_on:
                f.deprecated.add(r.deprecated_on)
            if r.replacement:
                f.replacements.add(r.replacement)
            if r.status:
                f.statuses.add(r.status.lower())
    return found


@dataclass
class PageReport:
    provider: str
    url: str
    added: list = field(default_factory=list)  # (id, retires_on)
    updated: list = field(default_factory=list)  # (id, field, old, new)
    conflicts: list = field(default_factory=list)  # (id, dates)
    ours: dict = field(default_factory=dict)  # id -> our retires_on, for each conflict
    new_entries: dict = field(default_factory=dict)  # id -> the entry each addition wrote
    compared: int = 0
    disagree: int = 0
    held: bool = False
    hold_reason: str = ""
    error: str = ""


def sync_page(url, provider, opts, text, doc, today) -> PageReport:
    """Apply one page to ``doc`` (the provider's data file, changed in place).

    Every change is planned first and written only if the page passes the health checks
    (``_hold_reason``), so a page whose layout changed writes nothing."""
    rep = PageReport(provider, url)
    found = collect(text, provider, opts)
    if not found:
        # The page loaded but has no table we can read: its layout has probably changed,
        # and this provider would silently stop being synced.
        rep.error = "no deprecation table found on the page"
        rep.held = True
        rep.hold_reason = "no deprecation table found, so its layout has probably changed"
        return rep
    index = _index(doc)
    plan = []  # ("add", new entry, id, None, None, date) or ("update", entry, id, field, old, new)
    for model_id, f in sorted(found.items()):
        retires = _page_date(f, opts)
        entry = _our_entry(model_id, f, found, index)
        if entry is not None:
            plan += _plan_update(rep, entry, model_id, f, retires)
        else:
            plan += _plan_add(rep, url, model_id, f, retires, opts, today)
    rep.hold_reason = _hold_reason(rep, plan)
    if rep.hold_reason:
        rep.held = True
        return rep
    for kind, target, model_id, key, old, new in plan:
        if kind == "add":
            doc["models"].append(target)
            index[model_id] = target
            rep.added.append((model_id, new))
            rep.new_entries[model_id] = target.copy()
        else:
            target[key] = new
            rep.updated.append((model_id, key, old, new))
    return rep


def _index(doc: dict) -> dict:
    """``{lowercased id: entry}`` for every ID in the data file."""
    index = {}
    for entry in doc["models"]:
        for model_id in entry["ids"]:
            index.setdefault(model_id.lower(), entry)
    return index


def _page_date(f: Found, opts: dict) -> date | None:
    """The page's one retirement date for a model: the earliest of a regional schedule,
    else its only date. None when it has none, or several that disagree."""
    if opts.get("regional") and f.retires:
        return min(f.retires)
    if len(f.retires) == 1:
        return next(iter(f.retires))
    return None


def _our_entry(model_id: str, f: Found, found: dict, index: dict) -> dict | None:
    entry = index.get(model_id)
    if entry is None and f.bare and f.bare in index:
        siblings = [m for m, x in found.items() if x.bare == f.bare]
        if len(siblings) == 1:
            entry = index[f.bare]  # we file the only version under the bare name
    return entry


def _plan_update(rep: PageReport, entry: dict, model_id: str, f: Found, retires) -> list:
    """Changes to a model we have; counts it toward the health check."""
    ours = entry.get("retires_on")
    page_dates = {d.isoformat() for d in f.retires}
    if f.retires:
        rep.compared += 1
        if ours not in page_dates and not (retires and ours == retires.isoformat()):
            rep.disagree += 1
    if retires is None and len(f.retires) > 1:
        if ours not in page_dates:
            rep.conflicts.append((model_id, sorted(page_dates)))
            rep.ours[model_id] = ours
        return []
    plan = []
    if retires and ours != retires.isoformat():
        plan.append(("update", entry, model_id, "retires_on", ours, retires.isoformat()))
    if f.deprecated and not entry.get("deprecated_on"):
        dep = min(f.deprecated).isoformat()
        plan.append(("update", entry, model_id, "deprecated_on", None, dep))
    if len(f.replacements) == 1 and entry.get("replacement") is None:
        repl = next(iter(f.replacements))
        if repl != model_id:
            plan.append(("update", entry, model_id, "replacement", None, repl))
    return plan


def _plan_add(rep: PageReport, url: str, model_id: str, f: Found, retires, opts, today) -> list:
    """A model we don't have: added when the page gives it one retirement date."""
    if retires is None:
        if len(f.retires) > 1:
            rep.conflicts.append((model_id, sorted(d.isoformat() for d in f.retires)))
        return []
    if opts.get("lists_active") and retires > today + timedelta(days=ADD_WITHIN_DAYS):
        if not any(s.startswith(("deprecat", "legacy", "retir")) for s in f.statuses):
            return []  # a current model; added once its retirement is near
    new = {
        "ids": [model_id],
        "deprecated_on": min(f.deprecated).isoformat() if f.deprecated else None,
        "retires_on": retires.isoformat(),
        "replacement": next(iter(f.replacements)) if len(f.replacements) == 1 else None,
        "notice_url": url,
    }
    return [("add", new, model_id, None, None, retires.isoformat())]


def _hold_reason(rep: PageReport, plan: list) -> str:
    """Why the page can't be trusted this week, or "" when it can."""
    if rep.compared >= MIN_COMPARED and rep.disagree / rep.compared > MAX_DISAGREE:
        return (
            f"the page disagrees with our data on {rep.disagree} of {rep.compared} models, "
            "so its layout has probably changed"
        )
    adds = sum(1 for p in plan if p[0] == "add")
    if adds >= MIN_COMPARED and rep.compared < MIN_COMPARED:
        return (
            f"the page would add {adds} models but shares only {rep.compared} with our data, "
            "too few to tell news from a changed layout"
        )
    return ""


def sync(data_dir=DATA_DIR, get=fetch, today=None, dry_run=False, pages=None) -> list:
    today = today or date.today()
    reports, docs, before = [], {}, {}
    for url, (provider, suffix, opts) in (pages or WRITE).items():
        path = data_dir / f"{provider}.json"
        if provider not in docs:
            before[provider] = path.read_text(encoding="utf-8")
            docs[provider] = json.loads(before[provider])
        try:
            text = get(url + suffix)
        except Exception as exc:  # one page must never stop the others
            rep = PageReport(provider, url, error=str(exc)[:200])
        else:
            rep = sync_page(url, provider, opts, text, docs[provider], today)
        reports.append(rep)
    for provider, doc in docs.items():
        if dump(doc) == before[provider]:
            continue
        # A file with an "active" list keeps its date: it says how fresh that list is.
        if "active" not in doc:
            doc["snapshot_date"] = today.isoformat()
        if not dry_run:
            (data_dir / f"{provider}.json").write_text(dump(doc), encoding="utf-8")
    return reports


def markdown(reports) -> str:
    added = sum(len(r.added) for r in reports)
    updated = sum(len(r.updated) for r in reports)
    out = [
        "## Official deprecation pages: data sync",
        "",
        f"Read {len(reports)} official pages (no API keys): {added} models added, "
        f"{updated} fields updated. Check each against its page before merging.",
        "",
    ]
    for r in reports:
        if not (r.added or r.updated or r.conflicts or r.held or r.error):
            continue
        out += [f"### {r.provider}: {r.url}", ""]
        if r.held:
            out.append(f"- **HOLD**: {r.hold_reason}. Nothing was written from it.")
        if r.error and not r.held:
            out.append(f"- Not read: {r.error}")
        for model_id, retires in r.added:
            out.append(f"- Added `{model_id}`, retires {retires}")
        for model_id, key, old, new in r.updated:
            out.append(f"- `{model_id}`: {key} {old or 'empty'} -> {new}")
        for model_id, dates in r.conflicts:
            out.append(
                f"- `{model_id}` is listed with several dates ({', '.join(dates)}): not changed"
            )
        out.append("")
    if not (added or updated or any(r.held or r.error or r.conflicts for r in reports)):
        out += ["No changes.", ""]
    return "\n".join(out)


CONFLICT_CHECK = "Official page lists several dates"


def review_doc(reports) -> dict:
    """What was written from the official pages and what a person must settle, for
    scripts.checks.review. Every row links to its page."""
    changes, items = [], []
    for r in reports:
        rows = []
        for m, d in r.added:  # every value a new entry got, not only its date
            entry = r.new_entries.get(m, {})
            rows.append((m, "retires_on", None, d))
            rows += [
                (m, k, None, entry[k]) for k in ("deprecated_on", "replacement") if entry.get(k)
            ]
        rows += r.updated
        changes += [
            {
                "source": "official page",
                "provider": r.provider,
                "model": m,
                "field": key,
                "old": old,
                "new": new,
                "url": r.url,
            }
            for m, key, old, new in rows
        ]
        items += [
            {
                "check": CONFLICT_CHECK,
                "provider": r.provider,
                "model": m,
                "ours": r.ours.get(m),
                "theirs": ", ".join(dates),
                "url": r.url,
            }
            for m, dates in r.conflicts
        ]
    ok = all(not r.error for r in reports)
    return {"checked": [CONFLICT_CHECK] if ok else [], "items": items, "changes": changes}


def main(argv: list | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--data-dir", type=Path, default=DATA_DIR)
    ap.add_argument("--dry-run", action="store_true", help="report only, write nothing")
    ap.add_argument("--report", type=Path, help="also write the report to this file")
    ap.add_argument(
        "--github-output", action="store_true", help="write hold=true|false to $GITHUB_OUTPUT"
    )
    ap.add_argument(
        "--review-out", type=Path, help="write changes and findings for the PR here, as JSON"
    )
    args = ap.parse_args(argv)

    reports = sync(args.data_dir, dry_run=args.dry_run)
    text = markdown(reports)
    print(text)
    if args.report:
        args.report.write_text(text, encoding="utf-8")
    if args.review_out:
        doc = review_doc(reports)
        args.review_out.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
    hold = any(r.held for r in reports)
    if hold:
        print("::warning::An official page could not be trusted this week; PR held.")
    if args.github_output:
        write_github_output(bool(hold))
    return 0


if __name__ == "__main__":
    sys.exit(main())
