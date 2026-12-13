#!/usr/bin/env python3
"""Sync model retirement dates from OpenRouter into the bundled registry.

OpenRouter's public model list (``GET /api/v1/models``, no API key needed) carries an
``expiration_date`` for models that are scheduled to go away. This script turns those into
registry entries:

* Providers that are **hand-curated** from official deprecation pages (OpenAI, Anthropic,
  Gemini) are never written to. Disagreements are only listed in the report, for a human to
  check against the official page.
* Every other provider gets a generated ``data/<provider>.json``. Entries are added or have
  their ``retires_on`` updated, but are **never deleted**: a model that vanished from
  OpenRouter is most likely retired, and ``check()`` must keep saying so. Hand-added fields
  (``replacement``, ``deprecated_on``, ``redirects_to``, ``notes``, ``notice_url``) are kept.
* ``data/openrouter.json`` holds **every** OpenRouter model with an expiry date, curated
  providers included, under its full OpenRouter ID (``openai/gpt-5``). It is what users who
  call models through OpenRouter get warned from: OpenRouter can stop serving a model on a
  different day than the provider, or retire variants the provider never had. It follows the
  same add/update/never-delete rules.
* ``data/openrouter.json`` also has an ``active`` list: **every** model OpenRouter serves
  today, by base ID (``:free`` and other variants share it). With it, ``check()`` reports an
  OpenRouter ID that OpenRouter doesn't list as *unknown*. A model that drops off the list is
  added as retired on OpenRouter, dated the day the sync first saw it missing. If more than
  ``MAX_VANISHED_SHARE`` of the list vanishes at once (a broken response, most likely),
  nothing is applied and the report says so.

Standard library only, so it runs anywhere without installing anything.

Usage::

    python -m scripts.sync.openrouter                      # fetch + write data files
    python -m scripts.sync.openrouter --dry-run            # print the report only
    python -m scripts.sync.openrouter --input models.json  # use a saved API response
    python -m scripts.sync.openrouter --report report.md   # also write the report (PR body)
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from endofmodel.registry import derived_aliases
from scripts.common import DATA_DIR, dump, get_json, http_get, write_github_output

# The bare URL lists only models with text output.
API_URL = "https://openrouter.ai/api/v1/models?output_modalities=all"
SOURCE_URL = "https://openrouter.ai/models"

# OpenRouter author prefix -> registry provider that is curated by hand from official pages.
CURATED = {"openai": "openai", "anthropic": "anthropic", "google": "gemini"}

# OpenRouter author prefix -> registry provider name, where the prefix isn't a good name.
RENAME = {
    "mistralai": "mistral",
    "meta-llama": "meta",
    "x-ai": "xai",
    "z-ai": "zai",
    "moonshotai": "moonshot",
    "bytedance-seed": "bytedance",
}

# Prefixes that are not model authors: OpenRouter's own routers, and "~" floating aliases
# (e.g. "~openai/gpt-latest") that always point at a live model.
SKIP_PREFIXES = {"openrouter"}

# Registry provider for "what OpenRouter itself will stop serving".
OPENROUTER = "openrouter"


# The findings this sync leaves for a person (Report.review_items, scripts.checks.review).
REVIEW_CHECKS = [
    "OpenRouter disagrees with a hand-curated file",
    "OpenRouter dropped the expiry date",
    "OpenRouter no longer lists the model",
]

_VALID_PROVIDER = re.compile(r"^[a-z0-9-]+$")

# More than this share of OpenRouter's list vanishing in one sync is treated as a bad response.
MAX_VANISHED_SHARE = 0.10
# endofmodel trusts the model list for 14 days (registry.OPENROUTER_LIST_FRESH). When the list
# hasn't changed, refresh its date once it is this old, so it never goes stale without
# opening a bot PR just to bump a date.
REFRESH_LIST_AFTER_DAYS = 3


@dataclass
class Report:
    added: list = field(default_factory=list)  # (provider, id, date)
    changed: list = field(default_factory=list)  # (provider, id, old, new)
    unlisted: list = field(default_factory=list)  # (provider, id, date) gone from OpenRouter
    unscheduled: list = field(default_factory=list)  # (provider, id, date) listed, no date now
    curated: list = field(default_factory=list)  # (provider, openrouter_id, or_date, ours)
    files: list = field(default_factory=list)
    catalog_added: list = field(default_factory=list)  # model IDs newly listed
    catalog_removed: list = field(default_factory=list)  # model IDs no longer listed
    catalog_size: int = 0
    catalog_blocked: str | None = None  # why the catalog change was not applied
    list_refreshed: bool = False  # unchanged model list, date refreshed
    # (openrouter_id, date): only some providers leave on that date; OpenRouter keeps serving it
    partly_leaving: list = field(default_factory=list)
    cleared: list = field(default_factory=list)  # (provider, id, date) date removed
    # (provider, id) -> OpenRouter ID, for the model-page link of each row above
    openrouter_ids: dict = field(default_factory=dict)

    def link(self, provider: str, model: str) -> str:
        """The OpenRouter page of a reported model (the model list, when unknown)."""
        or_id = self.openrouter_ids.get((provider, model)) or (model if "/" in model else None)
        return f"{SOURCE_URL.rsplit('/', 1)[0]}/{or_id}" if or_id else SOURCE_URL

    @property
    def has_changes(self) -> bool:
        # Any file written is a change, including a date-only refresh of the model list.
        return bool(
            self.added
            or self.changed
            or self.cleared
            or self.catalog_added
            or self.catalog_removed
            or self.files
        )

    def review_items(self) -> list:
        """What a person has to check against the official page (see scripts.checks.review):
        an OpenRouter date a hand-curated file disagrees with, and a dated model OpenRouter
        dropped the date for or stopped listing (a reprieve, or a retirement)."""
        items = [
            {
                "check": REVIEW_CHECKS[0],
                "provider": provider,
                "model": model,
                "ours": ours,
                "theirs": theirs,
                "url": self.link(provider, model),
            }
            for provider, model, theirs, ours in self.curated
        ]
        for check, rows in zip(REVIEW_CHECKS[1:], (self.unscheduled, self.unlisted), strict=True):
            items += [
                {
                    "check": check,
                    "provider": p,
                    "model": m,
                    "ours": d,
                    "theirs": None,
                    "url": self.link(p, m),
                }
                for p, m, d in rows
            ]
        return items

    def change_items(self) -> list:
        """The dates this sync wrote, for the PR description, each linking to the model's
        OpenRouter page."""
        rows = [(p, m, None, d) for p, m, d in self.added] + list(self.changed)
        rows += [(p, m, d, None) for p, m, d in self.cleared]
        return [
            {
                "source": "OpenRouter",
                "provider": p,
                "model": m,
                "field": "retires_on",
                "old": old,
                "new": new,
                "url": self.link(p, m),
            }
            for p, m, old, new in rows
        ]

    def to_markdown(self, today: date) -> str:
        out = [
            f"Sync of model expiry dates from the [OpenRouter models API]({API_URL}) "
            f"on {today.isoformat()}.",
            "",
            "> OpenRouter's `expiration_date` is when **OpenRouter** stops serving a model. "
            "It usually matches the provider's own retirement date, but please spot-check "
            "against the provider's deprecation page before merging, and fill in "
            "`replacement` where you know it.",
            "",
        ]

        def table(title: str, head: str, rows: Iterable[tuple]) -> None:
            rows = list(rows)
            if not rows:
                return
            out.append(f"### {title} ({len(rows)})")
            out.append("")
            out.append(head)
            out.append("|" + "---|" * head.count("|", 1))
            for r in rows:
                out.append("| " + " | ".join(f"`{c}`" if c else "—" for c in r) + " |")
            out.append("")

        table("New retirement dates", "| Provider | Model | Retires on |", self.added)
        table(
            "Changed retirement dates",
            "| Provider | Model | Was | Now |",
            self.changed,
        )
        table(
            "Need a human: hand-curated providers disagree with OpenRouter",
            "| Provider | OpenRouter model | OpenRouter date | Registry date |",
            self.curated,
        )
        table(
            "FYI: no longer listed on OpenRouter (kept in the registry)",
            "| Provider | Model | Retires on |",
            self.unlisted,
        )
        table(
            "FYI: still listed but OpenRouter dropped the expiry date (kept; check for a reprieve)",
            "| Provider | Model | Retires on |",
            self.unscheduled,
        )
        table(
            "FYI: only some providers leave; OpenRouter keeps serving these (no date recorded)",
            "| OpenRouter model | Date some providers leave |",
            self.partly_leaving,
        )
        table(
            "Removed: dates that no longer apply (only some providers leave)",
            "| Provider | Model | Was |",
            self.cleared,
        )
        if self.catalog_blocked:
            out += ["### HOLD: OpenRouter's model list not applied", "", self.catalog_blocked, ""]
        elif self.catalog_added or self.catalog_removed:
            out += [f"### OpenRouter's model list: {self.catalog_size} models", ""]
            if self.catalog_added:
                out.append(f"- {len(self.catalog_added)} new: " + _ids(self.catalog_added))
            if self.catalog_removed:
                out.append(
                    f"- {len(self.catalog_removed)} no longer listed, recorded as retired on "
                    "OpenRouter today: " + _ids(self.catalog_removed)
                )
            out.append("")
        if self.list_refreshed:
            out += [
                "OpenRouter's model list is unchanged; its date was refreshed so endofmodel "
                "keeps trusting it.",
                "",
            ]
        if self.files:
            out.append("Files updated: " + ", ".join(f"`{f}`" for f in self.files))
        if not (
            self.has_changes
            or self.curated
            or self.unlisted
            or self.unscheduled
            or self.partly_leaving
        ):
            out.append("No changes.")
        return "\n".join(out).rstrip() + "\n"


# --------------------------------------------------------------------------- helpers


def _ids(ids: list, limit: int = 40) -> str:
    shown = ", ".join(f"`{i}`" for i in ids[:limit])
    return shown + (f" and {len(ids) - limit} more" if len(ids) > limit else "")


def base_id(openrouter_id: str) -> str:
    """``"openai/gpt-5:free"`` -> ``"openai/gpt-5"``: variants share a schedule."""
    return openrouter_id.strip().lower().split(":", 1)[0]


def catalog_block(models: list, data_dir: Path) -> str | None:
    """Why this API response can't be trusted (too many models vanished at once), or None."""
    doc = load(OPENROUTER, data_dir) or {}
    old = set(doc.get("active", []))
    new = {base_id(m["id"]) for m in models if m.get("id")}
    vanished = old - new
    if old and len(vanished) > max(5, MAX_VANISHED_SHARE * len(old)):
        return (
            f"{len(vanished)} of {len(old)} models vanished from OpenRouter's list in one "
            "sync. That is more likely a broken API response than real retirements, so "
            "nothing from this OpenRouter sync was applied. Check "
            "https://openrouter.ai/models and re-run."
        )
    return None


def sync_catalog(
    models: list, data_dir: Path, today: date, report: Report, write: bool = True
) -> None:
    """Keep ``openrouter.json``'s ``active`` list equal to OpenRouter's model list, and record
    models that drop off it as retired on OpenRouter."""
    path = data_dir / f"{OPENROUTER}.json"
    doc = load(OPENROUTER, data_dir) or {
        "$schema": "./schema.json",
        "provider": OPENROUTER,
        "snapshot_date": today.isoformat(),
        "source_url": SOURCE_URL,
        "models": [],
    }
    listed = sorted({base_id(m["id"]) for m in models if m.get("id")})
    report.catalog_size = len(listed)
    before = doc.get("active", [])
    old, new = set(before), set(listed)
    vanished = sorted(old - new)
    blocked = catalog_block(models, data_dir)
    if blocked:
        report.catalog_blocked = blocked
        return
    report.catalog_added = sorted(new - old)
    report.catalog_removed = vanished
    known = {i.lower() for e in doc["models"] for i in e["ids"]}
    for mid in vanished:
        if mid in known:
            entry = next(e for e in doc["models"] if mid in {i.lower() for i in e["ids"]})
            if not entry.get("retires_on") or entry["retires_on"] > today.isoformat():
                entry["retires_on"] = today.isoformat()
                if entry.get("deprecated_on") and entry["deprecated_on"] > today.isoformat():
                    entry["deprecated_on"] = today.isoformat()
            continue
        doc["models"].append(
            {
                "ids": [mid],
                "deprecated_on": None,
                "retires_on": today.isoformat(),
                "replacement": None,
                "notes": (
                    "No longer in OpenRouter's model list; the sync first saw it missing on "
                    f"{today.isoformat()}."
                ),
            }
        )
    if listed == before:
        listed_on = doc.get("snapshot_date")
        stale = not listed_on or (today - date.fromisoformat(listed_on)).days >= (
            REFRESH_LIST_AFTER_DAYS
        )
        if stale:
            report.list_refreshed = True
            doc["snapshot_date"] = today.isoformat()
            if path.name not in report.files:
                report.files.append(path.name)
            if write:
                path.write_text(dump(doc), encoding="utf-8")
        return
    doc["active"] = listed
    doc["models"].sort(key=_sort_key)
    doc["snapshot_date"] = today.isoformat()
    if path.name not in report.files:
        report.files.append(path.name)
    if write:
        path.write_text(dump(doc), encoding="utf-8")


def fetch_models(url: str = API_URL) -> list:
    return get_json(url, timeout=60)["data"]


def provider_for(prefix: str) -> str | None:
    """Registry provider name for an OpenRouter author prefix, or None to skip it."""
    prefix = prefix.lower()
    if prefix.startswith("~") or prefix in SKIP_PREFIXES:
        return None
    if prefix in CURATED:
        return CURATED[prefix]
    name = RENAME.get(prefix, prefix)
    name = re.sub(r"[^a-z0-9-]+", "-", name).strip("-")
    return name if _VALID_PROVIDER.match(name) else None


def split_id(openrouter_id: str) -> tuple:
    """``"openai/gpt-5:batch"`` -> ``("openai", "gpt-5")``. Variants share one schedule."""
    prefix, _, rest = openrouter_id.partition("/")
    return prefix, rest.split(":", 1)[0]


def collect(models: list) -> dict:
    """Return ``{(provider, prefix, bare_id): expiration_date | None}`` for every listed model.

    ``None`` means the model is listed with no expiry. When variants disagree, the earliest
    date wins, so we warn too early rather than too late.
    """
    found: dict = {}
    for m in models:
        mid = m.get("id") or ""
        if "/" not in mid:
            continue
        prefix, bare = split_id(mid)
        provider = provider_for(prefix)
        if not provider or not bare:
            continue
        exp = m.get("expiration_date") or None
        if exp:
            exp = date.fromisoformat(exp[:10]).isoformat()
        key = (provider, prefix.lower(), bare.lower())
        if key not in found:
            found[key] = exp
        elif exp and (found[key] is None or exp < found[key]):
            found[key] = exp
    return found


def load(provider: str, data_dir: Path) -> dict | None:
    path = data_dir / f"{provider}.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def _sort_key(entry: dict) -> tuple:
    return (entry.get("retires_on") or "9999-99-99", entry["ids"][0])


# --------------------------------------------------------------------------- sync


def _check_curated(found: dict, data_dir: Path, report: Report) -> None:
    """Report OpenRouter dates that the hand-curated files don't agree with."""
    indexes: dict = {}
    for provider in set(CURATED.values()):
        doc = load(provider, data_dir) or {"models": []}
        idx = {i.lower(): e.get("retires_on") for e in doc["models"] for i in e["ids"]}
        for e in doc["models"]:  # undated aliases never override a listed ID
            for i in e["ids"]:
                for alias in derived_aliases(provider, i):
                    idx.setdefault(alias, e.get("retires_on"))
        indexes[provider] = idx

    for (provider, prefix, bare), exp in sorted(found.items()):
        if provider not in indexes or not exp:
            continue
        ours = indexes[provider].get(bare)
        if ours != exp:
            report.curated.append((provider, f"{prefix}/{bare}", exp, ours))


def _ids_for(provider: str, prefix: str, bare: str) -> list:
    if provider == OPENROUTER:
        return [f"{prefix}/{bare}"]  # bare IDs would collide across authors
    return [bare, f"{prefix}/{bare}"]


def _sync_provider(
    provider: str,
    listed: dict,
    data_dir: Path,
    today: date,
    report: Report,
    write: bool,
    clear: set = frozenset(),
) -> None:
    """``listed`` maps ``(prefix, bare_id) -> expiration_date | None`` for this provider.
    Entries for the ``(prefix, bare_id)`` keys in ``clear`` are removed: the date they
    record no longer applies (see :func:`openrouter_schedule`)."""
    doc = load(provider, data_dir) or {
        "$schema": "./schema.json",
        "provider": provider,
        "snapshot_date": today.isoformat(),
        "source_url": SOURCE_URL,
        "models": [],
    }
    by_id: dict = {}
    for e in doc["models"]:
        for i in e["ids"]:
            by_id[i.lower()] = e

    listed_ids = set()
    for prefix, bare in listed:
        listed_ids.update(_ids_for(provider, prefix, bare))

    for (prefix, bare), exp in sorted(listed.items()):
        ids = _ids_for(provider, prefix, bare)
        label = ids[0]
        report.openrouter_ids[(provider, label)] = f"{prefix}/{bare}"
        entry = next((by_id[i] for i in ids if i in by_id), None)
        if entry is not None and (prefix, bare) in clear:
            doc["models"].remove(entry)
            report.cleared.append((provider, label, entry.get("retires_on")))
            continue
        if entry is None:
            if not exp:
                continue  # healthy model, nothing to record
            entry = {
                "ids": ids,
                "deprecated_on": None,
                "retires_on": exp,
                "replacement": None,
                "notice_url": f"https://openrouter.ai/{prefix}/{bare}",
            }
            doc["models"].append(entry)
            for i in entry["ids"]:
                by_id[i] = entry
            report.added.append((provider, label, exp))
        elif exp and entry.get("retires_on") != exp:
            report.changed.append((provider, label, entry.get("retires_on"), exp))
            entry["retires_on"] = exp
            if entry.get("deprecated_on") and entry["deprecated_on"] > exp:
                entry["deprecated_on"] = exp  # keep the schema invariant
        elif not exp and entry.get("retires_on") and entry["retires_on"] > today.isoformat():
            report.unscheduled.append((provider, label, entry["retires_on"]))

    for e in doc["models"]:
        if not any(i.lower() in listed_ids for i in e["ids"]):
            if e.get("retires_on") and e["retires_on"] > today.isoformat():
                report.unlisted.append((provider, e["ids"][0], e["retires_on"]))
                or_id = next((i for i in e["ids"] if "/" in i), None)
                if or_id:
                    report.openrouter_ids[(provider, e["ids"][0])] = or_id

    path = data_dir / f"{provider}.json"
    if not doc["models"] and not path.exists():
        return  # nothing to record, and no file to update
    doc["models"].sort(key=_sort_key)
    before = path.read_text(encoding="utf-8") if path.exists() else None
    if (
        before is not None
        and dump({**doc, "snapshot_date": json.loads(before)["snapshot_date"]}) == before
    ):
        return  # no real change: don't bump snapshot_date, so no churn
    doc["snapshot_date"] = today.isoformat()
    report.files.append(path.name)
    if write:
        path.write_text(dump(doc), encoding="utf-8")


def hand_curated(data_dir: Path) -> set:
    """Providers whose data file comes from an official page, not from OpenRouter (Bedrock,
    Vertex AI, Azure, ...): the sync never writes to them."""
    out = set()
    for path in data_dir.glob("*.json"):
        if path.stem == "schema":
            continue
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            continue
        if isinstance(doc, dict) and not str(doc.get("source_url", "")).startswith(SOURCE_URL):
            out.add(doc.get("provider", path.stem))
    return out


_ENDPOINT_DATE = re.compile(r'[,{]\\?"deprecation_date\\?":(null|\\?"\d{4}-\d\d-\d\d)')


def endpoint_dates(openrouter_id: str) -> list | None:
    """The ``deprecation_date`` of each provider endpoint on the model's OpenRouter page
    (``None`` for an endpoint with no date), or ``None`` when the page can't be read.

    The API's ``expiration_date`` is set as soon as one endpoint has a date, but OpenRouter
    keeps serving the model through the others (``openai/gpt-5`` stays on Azure after OpenAI
    retires it). The page shows its "Retiring" banner only when every endpoint is dated.
    """
    try:
        page, _ = http_get(f"{SOURCE_URL.rsplit('/', 1)[0]}/{openrouter_id}")
    except OSError:
        return None
    found = _ENDPOINT_DATE.findall(page)
    return [None if v == "null" else v.lstrip('\\"') for v in found] or None


def openrouter_schedule(found: dict, endpoints, report: Report) -> tuple[dict, set]:
    """OpenRouter's own retirement dates, ``{(prefix, bare): date | None}``, and the models
    only some providers leave (their stored OpenRouter dates are to be removed).

    Retirements are per platform. OpenRouter retires a model when its last provider leaves:
    with every endpoint dated, that is the latest endpoint date; with one undated, OpenRouter
    keeps serving it. Without ``endpoints``, or when a page can't be read, the API's
    ``expiration_date`` is taken as is. The model authors' files keep the API date."""
    schedule, partly = {}, set()
    for (_provider, prefix, bare), exp in sorted(found.items()):
        key = (prefix, bare)
        dates = endpoints(f"{prefix}/{bare}") if exp and endpoints else None
        if not dates:
            schedule[key] = exp
        elif None in dates:
            schedule[key] = None
            partly.add(key)
            report.partly_leaving.append((f"{prefix}/{bare}", exp))
        else:
            schedule[key] = max(dates + [exp])
    return schedule, partly


def sync(
    models: list,
    data_dir: Path = DATA_DIR,
    today: date | None = None,
    write: bool = True,
    endpoints=None,
) -> Report:
    """``endpoints``: optional ``openrouter_id -> [date | None, ...]`` (see
    :func:`endpoint_dates`); without it the API's ``expiration_date`` is taken as is."""
    today = today or date.today()
    report = Report()
    # A response that looks broken must not change any file, not just the model list.
    blocked = catalog_block(models, data_dir)
    if blocked:
        report.catalog_blocked = blocked
        return report
    found = collect(models)
    _check_curated(found, data_dir, report)

    curated = set(CURATED.values()) | hand_curated(data_dir)
    schedule, partly = openrouter_schedule(found, endpoints, report)
    per_provider: dict = {OPENROUTER: schedule}
    for (provider, prefix, bare), exp in found.items():
        if provider not in curated:
            per_provider.setdefault(provider, {})[(prefix, bare)] = exp

    # Providers we already have a generated file for but that vanished from OpenRouter
    # entirely still need their "unlisted" report.
    for path in data_dir.glob("*.json"):
        name = path.stem
        if name == "schema" or name in curated:
            continue
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            continue
        if isinstance(doc, dict) and doc.get("provider") == name and "models" in doc:
            per_provider.setdefault(name, {})

    for provider in sorted(per_provider):
        clear = partly if provider == OPENROUTER else set()
        _sync_provider(provider, per_provider[provider], data_dir, today, report, write, clear)
    sync_catalog(models, data_dir, today, report, write)
    return report


def main(argv: list | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--input", type=Path, help="read a saved /api/v1/models response")
    ap.add_argument("--data-dir", type=Path, default=DATA_DIR)
    ap.add_argument("--report", type=Path, help="write the markdown report here")
    ap.add_argument("--dry-run", action="store_true", help="don't write data files")
    ap.add_argument(
        "--github-output",
        action="store_true",
        help="write hold=true|false to $GITHUB_OUTPUT (true when the response was refused)",
    )
    ap.add_argument("--review-out", type=Path, help="write what a person must check here, as JSON")
    args = ap.parse_args(argv)

    if args.input:
        raw = json.loads(args.input.read_text(encoding="utf-8"))
        models = raw["data"] if isinstance(raw, dict) else raw
    else:
        models = fetch_models()

    # A saved response is replayed as is; a live run checks each provider endpoint too.
    endpoints = None if args.input else endpoint_dates
    report = sync(models, args.data_dir, write=not args.dry_run, endpoints=endpoints)
    md = report.to_markdown(date.today())
    if args.report:
        args.report.write_text(md, encoding="utf-8")
    print(md)
    if report.catalog_blocked:
        print(f"::warning title=OpenRouter sync held::{report.catalog_blocked}")
    if args.review_out:
        doc = {
            # A refused response collects no findings: keep the stored ones.
            "checked": [] if report.catalog_blocked else REVIEW_CHECKS,
            "items": report.review_items(),
            "changes": report.change_items(),
        }
        args.review_out.write_text(dump(doc), encoding="utf-8")
    if args.github_output:
        write_github_output(bool(report.catalog_blocked))
    return 0


if __name__ == "__main__":
    sys.exit(main())
