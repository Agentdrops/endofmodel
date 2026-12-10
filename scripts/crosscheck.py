#!/usr/bin/env python3
"""Cross-check the registry against deprecations.info.

deprecations.info (MIT licensed) scrapes the official deprecation pages of several providers
every day and publishes the result as JSON (``/v1/deprecations.json``, no key needed). It is a
second pair of eyes, not a source: this script **never writes data**. It reports:

* **Possibly missing**: a model the feed lists for a provider endofmodel tracks, with no
  entry in our data. Check the official page, then add it.
* **Date differs**: both have the model, with different shutdown dates. One of the two is
  stale or wrong; the official page decides.

The feed collapses regional dates to the earliest one and only reads some pages, so a
difference is a prompt to look, not proof of an error.

Usage::

    python scripts/crosscheck.py                           # fetch the feed
    python scripts/crosscheck.py --input deprecations.json # use a saved copy
    python scripts/crosscheck.py --report crosscheck.md    # also write the report
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from endofmodel.registry import Registry, normalize  # noqa: E402

FEED_URL = "https://deprecations.info/v1/deprecations.json"
DATA_DIR = ROOT / "src" / "endofmodel" / "data"

# deprecations.info provider name -> registry provider. Any other provider it adds later is
# skipped (and counted in the report) until endofmodel tracks it.
PROVIDERS = {
    "OpenAI": "openai",
    "Anthropic": "anthropic",
    "Google": "gemini",
    "Google Vertex": "vertex",
    "AWS Bedrock": "bedrock",
    "Azure": "azure",
    "Groq": "groq",
    "Cohere": "cohere",
    "xAI": "xai",
    "Fireworks AI": "fireworks",
}
PLATFORM_PROVIDERS = {"vertex", "bedrock", "azure"}
# A real model ID, not a heading the scraper picked up ("Claude Sonnet 4.5 on Google Cloud").
_MODEL_ID = re.compile(r"[a-z0-9][a-z0-9._:@/-]*")


@dataclass
class Report:
    missing: list = field(default_factory=list)  # (provider, model_id, shutdown, url)
    differs: list = field(default_factory=list)  # (provider, model_id, ours, theirs, url)
    skipped: dict = field(default_factory=dict)  # feed provider -> count
    unreadable: list = field(default_factory=list)  # (provider, raw model_id)
    compared: int = 0

    def markdown(self) -> str:
        out = [
            "## Cross-check with deprecations.info",
            "",
            f"Compared {self.compared} entries for the providers endofmodel tracks. "
            "The feed is a prompt to look, not a source: confirm on the official page.",
            "",
        ]
        if self.differs:
            out += [
                "### Date differs",
                "",
                "| Provider | Model | endofmodel | deprecations.info | Source |",
                "|---|---|---|---|---|",
            ]
            out += [
                f"| {p} | `{m}` | {ours or 'none'} | {theirs or 'none'} | [link]({u}) |"
                for p, m, ours, theirs, u in self.differs
            ]
            out.append("")
        if self.missing:
            out += [
                f"<details><summary>Possibly missing: {len(self.missing)}</summary>",
                "",
                "| Provider | Model | Shutdown | Source |",
                "|---|---|---|---|",
            ]
            out += [f"| {p} | `{m}` | {s or 'none'} | [link]({u}) |" for p, m, s, u in self.missing]
            out += ["", "</details>", ""]
        if self.unreadable:
            names = ", ".join(f"{p}: {m!r}" for p, m in self.unreadable)
            out += [f"Not a model ID, skipped: {names}", ""]
        if not (self.differs or self.missing):
            out += ["No differences.", ""]
        return "\n".join(out)


def fetch(url: str = FEED_URL) -> list:
    req = urllib.request.Request(url, headers={"User-Agent": "endofmodel-crosscheck"})
    with urllib.request.urlopen(req, timeout=30) as resp:  # noqa: S310 (https URL)
        return json.load(resp)


def load_registry(data_dir: Path = DATA_DIR) -> Registry:
    docs = [
        json.loads(p.read_text(encoding="utf-8"))
        for p in sorted(data_dir.glob("*.json"))
        if p.name != "schema.json"
    ]
    return Registry(docs)


def _entry(registry: Registry, provider: str, model_id: str):
    if provider in PLATFORM_PROVIDERS:
        return registry.platform_entry(provider, model_id)
    entry = registry.lookup(model_id, provider)
    # lookup() falls back to other providers; only this provider's own entry counts here.
    return entry if entry is not None and entry.provider == provider else None


def crosscheck(feed: list, registry: Registry) -> Report:
    report = Report()
    seen = set()
    for item in feed:
        name = item.get("provider") or ""
        provider = PROVIDERS.get(name)
        if provider is None:
            report.skipped[name] = report.skipped.get(name, 0) + 1
            continue
        raw = (item.get("model_id") or "").strip()
        model_id = raw.lower()
        if not _MODEL_ID.fullmatch(model_id):
            report.unreadable.append((name, raw))
            continue
        if provider not in PLATFORM_PROVIDERS:
            model_id = normalize(model_id)[0]
        if (provider, model_id) in seen:
            continue
        seen.add((provider, model_id))
        report.compared += 1
        theirs = item.get("shutdown_date") or None
        url = item.get("url") or ""
        entry = _entry(registry, provider, model_id)
        if entry is None:
            report.missing.append((provider, model_id, theirs, url))
            continue
        ours = entry.retires_on.isoformat() if entry.retires_on else None
        if theirs and ours != theirs:
            report.differs.append((provider, model_id, ours, theirs, url))
    report.missing.sort()
    report.differs.sort()
    return report


def main(argv: list | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--input", type=Path, help="saved deprecations.json instead of fetching")
    ap.add_argument("--data-dir", type=Path, default=DATA_DIR)
    ap.add_argument("--report", type=Path, help="also write the report to this file")
    args = ap.parse_args(argv)

    try:
        feed = json.loads(args.input.read_text(encoding="utf-8")) if args.input else fetch()
    except Exception as exc:  # the cross-check must never break the sync
        text = (
            f"## Cross-check with deprecations.info\n\nSkipped: could not read the feed ({exc}).\n"
        )
    else:
        text = crosscheck(feed, load_registry(args.data_dir)).markdown()
    print(text)
    if args.report:
        args.report.write_text(text, encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
