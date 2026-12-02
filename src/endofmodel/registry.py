"""Loading and indexing the deprecation registry.

The registry ships inside the package (``endofmodel/data/*.json``) so it works
offline with zero network calls. Set ``ENDOFMODEL_REGISTRY_DIR`` to a folder of
JSON files in the same format to add or override entries (for example a fresher
snapshot, or models from an internal gateway).
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, replace
from datetime import date
from functools import lru_cache
from importlib import resources
from pathlib import Path

ENV_DIR = "ENDOFMODEL_REGISTRY_DIR"

# Prefixes used by gateways / SDKs in front of the bare model ID.
_PROVIDER_ALIASES = {
    "openai": "openai",
    "azure": "openai",
    "anthropic": "anthropic",
    "claude": "anthropic",
    "google": "gemini",
    "gemini": "gemini",
    "vertex_ai": "gemini",
    "google-genai": "gemini",
    "openrouter": "openrouter",
}
OPENROUTER = "openrouter"

# Providers whose undated alias always means the same model as the dated snapshot
# (one snapshot per version). Not OpenAI: "gpt-4o" can point at a newer snapshot than a
# deprecated "gpt-4o-2024-05-13".
_SNAPSHOT_ALIAS_PROVIDERS = {"anthropic"}
_DATED = re.compile(r"^(?P<base>.+)-\d{8}$")
_VERSION_DASH = re.compile(r"(?<=\d)-(?=\d(?!\d))")


def derived_aliases(provider: str, model_id: str) -> tuple:
    """Extra IDs that mean the same model, e.g. for ``claude-opus-4-5-20251101``:
    ``claude-opus-4-5`` (Anthropic's alias) and ``claude-opus-4.5`` (OpenRouter's ID).
    """
    if provider not in _SNAPSHOT_ALIAS_PROVIDERS:
        return ()
    m = _DATED.match(model_id.lower())
    if not m:
        return ()
    base = m["base"]
    return tuple(dict.fromkeys((base, _VERSION_DASH.sub(".", base))))


@dataclass(frozen=True)
class Entry:
    provider: str
    ids: tuple
    deprecated_on: date | None
    retires_on: date | None
    replacement: str | None
    redirects_to: str | None
    notice_url: str
    snapshot_date: date


def _d(value: str | None) -> date | None:
    return date.fromisoformat(value) if value else None


def _parse(doc: dict) -> Iterator[Entry]:
    provider = doc["provider"]
    snap = date.fromisoformat(doc["snapshot_date"])
    for m in doc["models"]:
        yield Entry(
            provider=provider,
            ids=tuple(m["ids"]),
            deprecated_on=_d(m.get("deprecated_on")),
            retires_on=_d(m.get("retires_on")),
            replacement=m.get("replacement"),
            redirects_to=m.get("redirects_to"),
            notice_url=m.get("notice_url") or doc["source_url"],
            snapshot_date=snap,
        )


def _bundled_docs() -> Iterable[dict]:
    pkg = resources.files("endofmodel") / "data"
    for item in sorted(pkg.iterdir(), key=lambda p: p.name):
        if item.name.endswith(".json") and item.name != "schema.json":
            yield json.loads(item.read_text(encoding="utf-8"))


def _override_docs() -> Iterable[dict]:
    folder = os.environ.get(ENV_DIR)
    if not folder:
        return
    for path in sorted(Path(folder).glob("*.json")):
        if path.name != "schema.json":
            yield json.loads(path.read_text(encoding="utf-8"))


class Registry:
    """In-memory index of model ID -> :class:`Entry`."""

    def __init__(self, docs: Iterable[dict]):
        self._by_id: dict[tuple, Entry] = {}
        self.entries: list[Entry] = []
        for doc in docs:
            for e in _parse(doc):
                self.entries.append(e)
                for model_id in e.ids:
                    # later docs (overrides) win
                    self._by_id[(e.provider, model_id.lower())] = e
        # Derived aliases never shadow an ID that a file lists explicitly.
        for e in self.entries:
            for model_id in e.ids:
                for alias in derived_aliases(e.provider, model_id):
                    self._by_id.setdefault((e.provider, alias), e)

    @property
    def providers(self) -> list[str]:
        return sorted({e.provider for e in self.entries})

    def all_ids(self) -> list[str]:
        return sorted({mid for (_, mid) in self._by_id})

    def lookup(self, model: str, provider: str | None = None) -> Entry | None:
        name, hint = normalize(model)
        provider = _PROVIDER_ALIASES.get((provider or hint or "").lower(), provider or hint)
        full = _openrouter_id(model)
        if provider == OPENROUTER:
            # Called through OpenRouter: its own schedule first, then the model author's
            # (OpenRouter can't keep serving a model its author has shut down).
            hit = self._by_id.get((OPENROUTER, full))
            if hit:
                return self._with_author_replacement(hit, full)
            name, hint = normalize(full)
            provider = _PROVIDER_ALIASES.get(hint or "", hint)
        if provider:
            hit = self._by_id.get((provider, name))
            if hit:
                return hit
        for p in self.providers:
            hit = self._by_id.get((p, name))
            if hit:
                return hit
        # "openai/gpt-5-image" with no provider given: only OpenRouter may know it.
        hit = self._by_id.get((OPENROUTER, full))
        return self._with_author_replacement(hit, full) if hit else None

    def _with_author_replacement(self, hit: Entry, full: str) -> Entry:
        """OpenRouter doesn't publish replacements; borrow the model author's, if known."""
        if hit.replacement:
            return hit
        name, hint = normalize(full)
        author = self._by_id.get((_PROVIDER_ALIASES.get(hint or "", hint), name))
        if author and author.replacement:
            return replace(hit, replacement=author.replacement)
        return hit


def normalize(model: str) -> tuple:
    """Return ``(bare_model_id, provider_hint)``.

    Handles ``models/gemini-2.5-pro`` (Gemini REST), ``openai/gpt-4o``
    (OpenRouter / LiteLLM style), ``openrouter/openai/gpt-4o`` (LiteLLM via OpenRouter)
    and stray whitespace/case.
    """
    name = model.strip().lower()
    hint = None
    if name.startswith("openrouter/"):
        return name[len("openrouter/") :], OPENROUTER
    if name.startswith("models/"):
        name, hint = name[len("models/") :], "gemini"
    if "/" in name:
        prefix, rest = name.split("/", 1)
        if prefix in _PROVIDER_ALIASES:
            name, hint = rest, prefix
    return name, hint


def _openrouter_id(model: str) -> str:
    """``"openrouter/openai/gpt-5:batch"`` -> ``"openai/gpt-5"`` (variants share a schedule)."""
    name = model.strip().lower()
    if name.startswith("openrouter/"):
        name = name[len("openrouter/") :]
    return name.split(":", 1)[0]


@lru_cache(maxsize=1)
def get_registry() -> Registry:
    return Registry([*_bundled_docs(), *_override_docs()])


def reload() -> Registry:
    """Drop the cached registry (e.g. after changing ENDOFMODEL_REGISTRY_DIR)."""
    get_registry.cache_clear()
    return get_registry()
