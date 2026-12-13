#!/usr/bin/env python3
"""Cross-check the registry against public model lists that need no API key.

* **deprecations.info** (MIT licensed) scrapes the official deprecation pages of several
  providers every day (``/v1/deprecations.json``).
* **LiteLLM's model file** (``model_prices_and_context_window.json``) carries a
  ``deprecation_date`` and usually a ``deprecation_source`` link for over a thousand models,
  across Bedrock, Azure, OpenAI, Together, Fireworks, Mistral, Gemini, Vertex and more.
* **models.dev** marks models ``"status": "deprecated"`` across hundreds of providers (no dates).

They are second pairs of eyes, not sources: this script **never writes model data**. It also
remembers which providers each source lists that endofmodel doesn't track
(``.github/state/providers-seen.json``), so a provider that appears for the first time is
called out: the cue to add a data file for it (see CONTRIBUTING.md, "Adding a provider").
It reports:

* **Possibly missing**: a model the feed lists for a provider endofmodel tracks, with no
  entry in our data. Check the official page, then add it.
* **Date differs**: both have the model, with different shutdown dates. One of the two is
  stale or wrong; the official page decides.

The feed collapses regional dates to the earliest one and only reads some pages, so a
difference is a prompt to look, not proof of an error.

Usage::

    python -m scripts.checks.crosscheck                           # fetch all three
    python -m scripts.checks.crosscheck --input deprecations.json # saved deprecations.info copy
    python -m scripts.checks.crosscheck --litellm-input l.json --modelsdev-input m.json
    python -m scripts.checks.crosscheck --report crosscheck.md    # also write the report
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

from endofmodel.platforms import azure_id, bedrock_id, vertex_id
from endofmodel.registry import Registry, normalize
from scripts.common import DATA_DIR, STATE_DIR, get_json

FEED_URL = "https://deprecations.info/v1/deprecations.json"
LITELLM_URL = (
    "https://raw.githubusercontent.com/BerriAI/litellm/main/model_prices_and_context_window.json"
)
MODELSDEV_URL = "https://models.dev/api.json"
SEEN = STATE_DIR / "providers-seen.json"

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

# LiteLLM's litellm_provider -> registry provider.
LITELLM_PROVIDERS = {
    "openai": "openai",
    "text-completion-openai": "openai",
    "anthropic": "anthropic",
    "gemini": "gemini",
    "vertex_ai": "vertex",
    "vertex_ai-language-models": "vertex",
    "vertex_ai-anthropic_models": "vertex",
    "vertex_ai-embedding-models": "vertex",
    "vertex_ai-llama_models": "vertex",
    "vertex_ai-deepseek_models": "vertex",
    "vertex_ai-ai21_models": "vertex",
    "vertex_ai-mistral_models": "vertex",
    "bedrock": "bedrock",
    "bedrock_converse": "bedrock",
    "bedrock_mantle": "bedrock",
    "azure": "azure",
    "azure_ai": "azure",
    "mistral": "mistral",
    "codestral": "mistral",
    "text-completion-codestral": "mistral",
    "groq": "groq",
    "fireworks_ai": "fireworks",
    "together_ai": "together",
    "cohere": "cohere",
    "cohere_chat": "cohere",
    "xai": "xai",
    "deepseek": "deepseek",
    "perplexity": "perplexity",
    "dashscope": "qwen",
    "ai21": "ai21",
    "openrouter": "openrouter",
}
# models.dev provider ID -> registry provider.
MODELSDEV_PROVIDERS = {
    "openai": "openai",
    "anthropic": "anthropic",
    "google": "gemini",
    "google-vertex": "vertex",
    "google-vertex-anthropic": "vertex",
    "amazon-bedrock": "bedrock",
    "azure": "azure",
    "mistral": "mistral",
    "groq": "groq",
    "fireworks-ai": "fireworks",
    "togetherai": "together",
    "cohere": "cohere",
    "xai": "xai",
    "deepseek": "deepseek",
    "perplexity": "perplexity",
    "alibaba": "qwen",
    "ai21": "ai21",
    "openrouter": "openrouter",
}
# LiteLLM route segments before the model ID ("bedrock/converse/us-east-1/...").
_ROUTE_SEGMENT = re.compile(
    r"(?:[a-z_]+_ai|azure|bedrock|converse|invoke|mantle|vertex_ai|gemini|openai|anthropic"
    r"|mistral|codestral|groq|xai|deepseek|perplexity|cohere|cohere_chat|dashscope|ai21"
    r"|openrouter|[a-z]{2}(?:-gov)?-[a-z]+-\d)"
)
# A real model ID, not a heading the scraper picked up ("Claude Sonnet 4.5 on Google Cloud").
_MODEL_ID = re.compile(r"[a-z0-9][a-z0-9._:@/-]*")


def from_litellm(raw: dict) -> list:
    """LiteLLM's model file -> feed items (provider already ours), deprecated models only."""
    items = []
    for key, info in raw.items():
        if key == "sample_spec" or not isinstance(info, dict) or not info.get("deprecation_date"):
            continue  # sample_spec documents the file's fields: not a model
        provider = LITELLM_PROVIDERS.get(info.get("litellm_provider") or "")
        if provider is None:
            items.append({"provider": info.get("litellm_provider") or "?", "model_id": key})
            continue
        parts = key.split("/")
        if any("commitment" in p for p in parts):
            continue  # Bedrock provisioned-throughput prices, not model IDs
        keep = 1 if provider in ("together", "fireworks", "openrouter") else 0
        while len(parts) > 1 + keep and _ROUTE_SEGMENT.fullmatch(parts[0]):
            parts.pop(0)
        items.append(
            {
                "provider": provider,
                "model_id": "/".join(parts),
                "shutdown_date": str(info["deprecation_date"])[:10],
                "url": info.get("deprecation_source") or "",
            }
        )
    return items


def from_modelsdev(raw: dict) -> list:
    """models.dev's api.json -> feed items for models it marks deprecated (no dates)."""
    items = []
    for pid, pinfo in raw.items():
        for key, model in ((pinfo or {}).get("models") or {}).items():
            if (model or {}).get("status") != "deprecated":
                continue
            items.append(
                {
                    "provider": MODELSDEV_PROVIDERS.get(pid, pid),
                    "model_id": model.get("id") or key,
                    "shutdown_date": None,
                    "url": f"https://models.dev/?search={key}",
                }
            )
    return items


SOURCES = {
    # name -> (default URL, adapter, provider map used by crosscheck)
    "deprecations.info": (FEED_URL, lambda raw: raw, PROVIDERS),
    "LiteLLM": (LITELLM_URL, from_litellm, None),
    "models.dev": (MODELSDEV_URL, from_modelsdev, None),
}


@dataclass
class Report:
    missing: list = field(default_factory=list)  # (provider, model_id, shutdown, url)
    differs: list = field(default_factory=list)  # (provider, model_id, ours, theirs, url)
    skipped: dict = field(default_factory=dict)  # feed provider -> count
    unreadable: list = field(default_factory=list)  # (provider, raw model_id)
    compared: int = 0
    source: str = "deprecations.info"

    @property
    def review_check(self) -> str:
        return f"{self.source} has a different date"

    def review_items(self) -> list:
        """Dates the feed disagrees with, for a person to check (see scripts.checks.review)."""
        return [
            {
                "check": self.review_check,
                "provider": p,
                "model": m,
                "ours": ours,
                "theirs": theirs,
                "url": url,
            }
            for p, m, ours, theirs, url in self.differs
        ]

    def markdown(self) -> str:
        out = [
            f"## Cross-check with {self.source}",
            "",
            f"Compared {self.compared} entries for the providers endofmodel tracks. "
            "The feed is a prompt to look, not a source: confirm on the official page.",
            "",
        ]
        if self.differs:
            out += [
                "### Date differs",
                "",
                f"| Provider | Model | endofmodel | {self.source} | Source |",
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
            names = ", ".join(f"{p}: {m!r}" for p, m in self.unreadable[:20])
            more = f" and {len(self.unreadable) - 20} more" if len(self.unreadable) > 20 else ""
            out += [f"Not a model ID, skipped: {names}{more}", ""]
        if self.skipped:
            top = sorted(self.skipped.items(), key=lambda kv: (-kv[1], kv[0]))
            listed = ", ".join(f"{name} ({n})" for name, n in top[:15])
            more = f" and {len(top) - 15} more" if len(top) > 15 else ""
            out += [
                f"Providers endofmodel doesn't track, not compared: {listed}{more}. "
                "Candidates for new data files.",
                "",
            ]
        if not (self.differs or self.missing):
            out += ["No differences." if self.compared else "Nothing to compare.", ""]
        return "\n".join(out)


def fetch(url: str = FEED_URL) -> list:
    return get_json(url)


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


def crosscheck(
    feed: list, registry: Registry, source: str = "deprecations.info", providers: dict | None = None
) -> Report:
    """Compare ``feed`` items (``provider``, ``model_id``, ``shutdown_date``, ``url``) with the
    registry. ``providers`` maps the feed's provider names to ours; ``None`` means the feed
    already uses our names (LiteLLM and models.dev, after their adapters)."""
    report = Report(source=source)
    if providers is None and source == "deprecations.info":
        providers = PROVIDERS
    tracked = set(registry.providers)
    seen = set()
    for item in feed:
        if not isinstance(item, dict):
            report.unreadable.append(("?", repr(item)[:40]))
            continue
        name = item.get("provider") or ""
        provider = providers.get(name) if providers is not None else name
        if provider not in tracked:
            provider = None
        if provider is None:
            report.skipped[name] = report.skipped.get(name, 0) + 1
            continue
        raw = (item.get("model_id") or "").strip()
        model_id = raw.lower()
        if not _MODEL_ID.fullmatch(model_id):
            report.unreadable.append((name, raw))
            continue
        if provider == "bedrock":
            model_id = bedrock_id(model_id) or model_id
        elif provider == "vertex":
            model_id = (vertex_id(model_id, "vertex") or (model_id,))[0]
        elif provider == "azure":
            model_id = (azure_id(model_id, "azure") or (model_id,))[0]
        elif provider not in ("together", "fireworks", "openrouter"):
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


def new_providers(reports: dict, seen: dict) -> dict:
    """Untracked providers each source lists now but didn't last time. Updates ``seen``.

    A source seen for the first time only records its list, so the first run doesn't call
    every provider new."""
    found = {}
    for source, report in reports.items():
        now = sorted(report.skipped)
        before = seen.get(source)
        if before is not None:
            added = [name for name in now if name not in set(before) and name not in ("", "?")]
            if added:
                found[source] = {name: report.skipped[name] for name in added}
        seen[source] = sorted(set(now) | set(before or []))
    return found


def new_providers_markdown(found: dict) -> str:
    if not found:
        return ""
    out = [
        "## New providers",
        "",
        "Listed with deprecations for the first time by a source endofmodel cross-checks, and "
        "not tracked yet. If it's a real API provider, add a data file and its official "
        'deprecation page (CONTRIBUTING.md, "Adding a provider").',
        "",
    ]
    for source, names in found.items():
        out.append(f"- {source}: " + ", ".join(f"`{n}` ({c})" for n, c in names.items()))
    return "\n".join(out + [""])


def main(argv: list | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--input", type=Path, help="saved deprecations.json instead of fetching")
    ap.add_argument("--litellm-input", type=Path, help="saved LiteLLM model file")
    ap.add_argument("--modelsdev-input", type=Path, help="saved models.dev api.json")
    ap.add_argument(
        "--only", choices=sorted(SOURCES), action="append", help="check only these sources"
    )
    ap.add_argument("--data-dir", type=Path, default=DATA_DIR)
    ap.add_argument("--report", type=Path, help="also write the report to this file")
    ap.add_argument("--seen", type=Path, default=SEEN, help="untracked providers seen so far")
    ap.add_argument("--no-save", action="store_true", help="don't update the --seen file")
    ap.add_argument("--review-out", type=Path, help="write what a person must check here, as JSON")
    args = ap.parse_args(argv)

    inputs = {
        "deprecations.info": args.input,
        "LiteLLM": args.litellm_input,
        "models.dev": args.modelsdev_input,
    }
    registry = load_registry(args.data_dir)
    parts, reports = [], {}
    for source, (url, adapt, providers) in SOURCES.items():
        if args.only and source not in args.only:
            continue
        path = inputs[source]
        # Each source must never break the sync: any failure becomes a "Skipped" line.
        try:
            raw = json.loads(path.read_text(encoding="utf-8")) if path else fetch(url)
            feed = adapt(raw)
            if not isinstance(feed, list):
                raise ValueError(f"expected a list of entries, got {type(feed).__name__}")
            reports[source] = crosscheck(feed, registry, source, providers)
            parts.append(reports[source].markdown())
        except Exception as exc:
            parts.append(f"## Cross-check with {source}\n\nSkipped: could not read it ({exc}).\n")
    seen = {}
    if args.seen.exists():
        try:
            seen = json.loads(args.seen.read_text(encoding="utf-8"))
        except ValueError:
            seen = {}
        if not isinstance(seen, dict):  # a hand-edited or corrupted file: start over
            seen = {}
    found = new_providers(reports, seen)
    if reports and not args.no_save:
        args.seen.parent.mkdir(parents=True, exist_ok=True)
        args.seen.write_text(json.dumps(seen, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    text = "\n".join(filter(None, [new_providers_markdown(found), *parts]))
    print(text)
    if args.report:
        args.report.write_text(text, encoding="utf-8")
    if args.review_out:
        # Only the sources that were read count as checked: a feed that failed today keeps
        # its earlier findings instead of raising them again as new tomorrow.
        doc = {
            "checked": [r.review_check for r in reports.values()],
            "items": [i for r in reports.values() for i in r.review_items()],
        }
        args.review_out.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
