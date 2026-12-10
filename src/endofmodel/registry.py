"""Loading and indexing the deprecation registry.

The registry ships inside the package (``endofmodel/data/*.json``) so it works
offline. A newer copy downloaded by :mod:`endofmodel.remote` (``endofmodel update``, the
CLI, or ``ENDOFMODEL_AUTO_UPDATE=1``) is used instead when there is one. Set
``ENDOFMODEL_REGISTRY_DIR`` to a folder of JSON files in the same format to add or override
entries on top (for example models from an internal gateway).
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, replace
from datetime import date, timedelta
from functools import lru_cache
from importlib import resources
from pathlib import Path

from . import remote
from .platforms import PLATFORMS, vertex_model

ENV_DIR = "ENDOFMODEL_REGISTRY_DIR"

# Prefixes used by gateways / SDKs in front of the bare model ID.
_PROVIDER_ALIASES = {
    "openai": "openai",
    "azure": "azure",
    "azure_ai": "azure",
    "anthropic": "anthropic",
    "claude": "anthropic",
    "google": "gemini",
    "gemini": "gemini",
    "google-genai": "gemini",
    "openrouter": "openrouter",
    "bedrock": "bedrock",
    "bedrock_mantle": "bedrock",
    # Vertex AI serves several authors' models: the model ID says whose it is.
    "vertex_ai": None,
    "vertex": None,
    "mistral": "mistral",
    "mistralai": "mistral",
    "groq": "groq",
    "fireworks_ai": "fireworks",
    "fireworks": "fireworks",
    "cohere": "cohere",
    "cohere_chat": "cohere",
    "xai": "xai",
    "x-ai": "xai",
    "deepseek": "deepseek",
    "together_ai": "together",
    "together": "together",
    "perplexity": "perplexity",
    "dashscope": "qwen",
    "qwen": "qwen",
    "ai21": "ai21",
}
OPENROUTER = "openrouter"
# How old OpenRouter's model list may be and still mark unlisted IDs as unknown.
# The sync runs daily, but a held PR waits for a person: allow two weeks before the list is
# treated as too old to say a model is unknown.
OPENROUTER_LIST_FRESH = timedelta(days=14)
# A provider's list of active models (anthropic.json) is updated by hand from the official
# models page. Past this age a model released since could be missing from it, so the list
# stops marking IDs unknown rather than warn about a real new model.
ACTIVE_LIST_FRESH = timedelta(days=30)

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


def _active_aliases(provider: str, model_id: str) -> tuple:
    """Other spellings of an active ID: its undated alias, and OpenRouter's dotted version
    (``claude-opus-4-6`` -> ``claude-opus-4.6``)."""
    ids = (model_id, *derived_aliases(provider, model_id))
    if provider in _SNAPSHOT_ALIAS_PROVIDERS:
        ids += tuple(_VERSION_DASH.sub(".", i) for i in ids)
    return tuple(dict.fromkeys(ids))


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
    retirement_note: str | None = None  # shown to users; see schema.json


def _parse_date(value: str | None) -> date | None:
    return date.fromisoformat(value) if value else None


def _parse(doc: dict) -> Iterator[Entry]:
    provider = doc["provider"]
    snap = date.fromisoformat(doc["snapshot_date"])
    for m in doc["models"]:
        yield Entry(
            provider=provider,
            ids=tuple(m["ids"]),
            deprecated_on=_parse_date(m.get("deprecated_on")),
            retires_on=_parse_date(m.get("retires_on")),
            replacement=m.get("replacement"),
            redirects_to=m.get("redirects_to"),
            notice_url=m.get("notice_url") or doc["source_url"],
            snapshot_date=snap,
            retirement_note=m.get("retirement_note"),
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

    def __init__(self, docs: Iterable[dict], info: remote.DataInfo | None = None):
        self.info = info  # where the data came from (bundled or downloaded)
        self._by_id: dict[tuple, Entry] = {}
        self.entries: list[Entry] = []
        # Providers that list their active models too:
        # provider -> (ID shape, active IDs, date of that list).
        self._tracked: dict[str, tuple] = {}
        # Every model OpenRouter serves (base IDs), from openrouter.json's "active" list.
        self._openrouter_listed: set = set()
        self._openrouter_listed_on: date | None = None
        for doc in docs:
            if doc.get("provider") == OPENROUTER and doc.get("active"):
                self._openrouter_listed = {m.lower() for m in doc["active"]}
                self._openrouter_listed_on = _parse_date(doc.get("snapshot_date"))
            if doc.get("id_pattern") and "active" in doc:
                provider = doc["provider"]
                active = set()
                for model_id in doc["active"]:
                    model_id = model_id.lower()
                    active.add(model_id)
                    active.update(_active_aliases(provider, model_id))
                pattern = re.compile(doc["id_pattern"], re.IGNORECASE)
                self._tracked[provider] = (pattern, active, _parse_date(doc.get("snapshot_date")))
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

    def platform_entry(self, platform: str, model_id: str) -> Entry | None:
        """A cloud platform's own record for ``model_id`` (already in the platform's form)."""
        return self._by_id.get((platform, model_id))

    def all_ids(self) -> list[str]:
        return sorted({mid for (_, mid) in self._by_id})

    def id_patterns(self) -> list[str]:
        """Regexes for the ID shapes of providers that also list their active models."""
        return [p.pattern for p, _, _ in self._tracked.values()]

    def unlisted_provider(
        self, model: str, provider: str | None = None, today: date | None = None
    ) -> str | None:
        """For an ID with no deprecation entry: the tracked provider whose ID shape it has
        but whose active list doesn't include it, i.e. an *unknown* model. ``None`` if it is
        on an active list, or isn't shaped like any tracked provider's IDs."""
        name, hint = normalize(model)
        provider = _PROVIDER_ALIASES.get((provider or hint or "").lower(), provider or hint)
        if provider == OPENROUTER and self._openrouter_listed:
            # OpenRouter adds models almost daily: only a recent copy of its list can say an
            # ID isn't on it. With older data, a model released since then is just unseen.
            listed_on = self._openrouter_listed_on
            if listed_on is None or (today or date.today()) - listed_on > OPENROUTER_LIST_FRESH:
                return None
            full = _openrouter_id(model)
            spellings = {full, f"openrouter/{full}", _VERSION_DASH.sub(".", full)}
            return None if spellings & self._openrouter_listed else OPENROUTER
        if provider == OPENROUTER:
            name, hint = normalize(_openrouter_id(model))
            provider = _PROVIDER_ALIASES.get(hint or "", hint)
        for p, (pattern, active, listed_on) in self._tracked.items():
            if provider and provider != p:
                continue
            if pattern.fullmatch(name):
                if name in active:
                    return None
                if listed_on is None or (today or date.today()) - listed_on > ACTIVE_LIST_FRESH:
                    return None  # too old to tell a typo from a model released since
                return p
        return None

    def lookup(
        self, model: str, provider: str | None = None, today: date | None = None
    ) -> Entry | None:
        name, hint = normalize(model)
        provider = _PROVIDER_ALIASES.get((provider or hint or "").lower(), provider or hint)
        full = _openrouter_id(model)
        if provider == OPENROUTER:
            # Called through OpenRouter: only OpenRouter's own schedule counts, like any
            # platform. It often keeps serving a model through another host after the
            # author retires it (openai/gpt-5 stays on Azure after OpenAI's 2026-12-11).
            hit = self._by_id.get((OPENROUTER, full))
            return self._with_author_replacement(hit, full) if hit else None
        if provider:
            # A host's own IDs can carry another author's prefix (Groq's "qwen/qwen3-32b").
            hit = self._by_id.get((provider, name)) or self._by_id.get(
                (provider, model.strip().lower())
            )
            if hit:
                return hit
        hits = []
        for p in self.providers:
            if p in PLATFORMS and p != provider:
                continue  # platform data only for IDs written the platform's way
            hit = self._by_id.get((p, name))
            if hit:
                hits.append(hit)
        if hits:
            # Two hosts with different schedules for the same ID (Groq and Together both
            # serve meta-llama/llama-guard-4-12b): with no provider given, it's ambiguous.
            if len({(h.deprecated_on, h.retires_on) for h in hits}) > 1:
                # Unless every host has already shut it down: then it's retired either
                # way, since the last of those days.
                today = today or date.today()
                if all(h.retires_on and h.retires_on <= today for h in hits):
                    return max(hits, key=lambda h: h.retires_on)
                return None
            return hits[0]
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
    (OpenRouter / LiteLLM style), ``openrouter/openai/gpt-4o`` (LiteLLM via OpenRouter),
    Vertex AI IDs (``claude-sonnet-4-5@20250929``, ``vertex_ai/...``,
    ``projects/.../publishers/anthropic/models/...``) and stray whitespace/case. Amazon Bedrock
    IDs are handled by :func:`endofmodel.platforms.bedrock_id`.
    """
    name = model.strip().lower()
    hint = None
    if name.startswith("openrouter/"):
        return name[len("openrouter/") :], OPENROUTER
    if name.startswith(("vertex_ai/", "vertex/")):
        name = name.split("/", 1)[1]
        hint = "gemini" if name.startswith("gemini") else None
    name, vertex_hint = vertex_model(name)
    hint = vertex_hint or hint
    if name.startswith("models/"):
        name, hint = name[len("models/") :], "gemini"
    if "/" in name:
        prefix, rest = name.split("/", 1)
        if prefix in _PROVIDER_ALIASES:
            name, hint = rest, (prefix if _PROVIDER_ALIASES[prefix] else hint)
    name, vertex_hint = vertex_model(name)  # "anthropic/claude-x@20250101"
    return name, vertex_hint or hint


def _openrouter_id(model: str) -> str:
    """``"openrouter/openai/gpt-5:batch"`` -> ``"openai/gpt-5"`` (variants share a schedule)."""
    name = model.strip().lower()
    if name.startswith("openrouter/"):
        name = name[len("openrouter/") :]
    return name.split(":", 1)[0]


_auto_checked = False


@lru_cache(maxsize=1)
def _build() -> Registry:
    docs, info = remote.choose(list(_bundled_docs()))
    return Registry([*docs, *_override_docs()], info)


def get_registry() -> Registry:
    """The registry in use. With ``ENDOFMODEL_AUTO_UPDATE=1``, the first call in a process
    also downloads fresh data if the saved copy is due for a check."""
    global _auto_checked
    if not _auto_checked and remote.auto_update_enabled():
        _auto_checked = True
        remote.refresh()
    return _build()


def first_load_may_block() -> bool:
    """True until the registry is loaded, if loading may download data (auto-update on)."""
    return not _auto_checked and remote.auto_update_enabled()


def data_info() -> remote.DataInfo | None:
    """Which data is in use: bundled or downloaded, its version, and how old it is."""
    return get_registry().info


def reload() -> Registry:
    """Drop the cached registry (e.g. after changing ENDOFMODEL_REGISTRY_DIR)."""
    _build.cache_clear()
    return get_registry()
