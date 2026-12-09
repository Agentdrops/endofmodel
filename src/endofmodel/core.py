"""Public lookup API: ``check()`` and ``assert_models_ok()``."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from enum import Enum

from .exceptions import ModelExpiringError
from .registry import Entry, get_registry


class Status(str, Enum):
    ACTIVE = "active"  # not in the registry / nothing announced
    DEPRECATED = "deprecated"  # announced, still works
    RETIRED = "retired"  # past retirement: calls fail
    REDIRECTED = "redirected"  # past retirement: calls silently go to another model
    UNKNOWN = "unknown"  # shaped like a tracked provider's model, but on none of its lists


@dataclass(frozen=True)
class ModelStatus:
    model: str
    status: Status
    provider: str | None = None
    deprecated_on: date | None = None
    retires_on: date | None = None
    replacement: str | None = None
    redirects_to: str | None = None
    notice_url: str | None = None
    days_left: int | None = None

    @property
    def is_ok(self) -> bool:
        return self.status is Status.ACTIVE

    def describe(self) -> str:
        if self.status is Status.ACTIVE:
            return f"{self.model}: no deprecation announced"
        if self.status is Status.UNKNOWN:
            return (
                f"{self.model} ({self.provider}) is an unknown model ID: it is not on "
                f"{self.provider}'s list of active or deprecated models. Check it for a typo; "
                f"if it was retired, endofmodel's data is missing it."
            )
        where = "via OpenRouter" if self.provider == "openrouter" else self.provider
        parts = [f"{self.model} ({where})"]
        if self.status is Status.DEPRECATED:
            if self.retires_on:
                parts.append(
                    f"is deprecated and retires on {self.retires_on} ({self.days_left} days left)"
                )
            else:
                parts.append("is deprecated (retirement date not announced yet)")
        elif self.status is Status.REDIRECTED:
            parts.append(
                f"was retired on {self.retires_on}; requests are now silently "
                f"served by {self.redirects_to}"
            )
        else:
            parts.append(f"was retired on {self.retires_on} and no longer works")
        if self.replacement:
            parts.append(f"-> use {self.replacement}")
        if self.notice_url:
            parts.append(f"[{self.notice_url}]")
        return " ".join(parts)


def _status_from_entry(model: str, e: Entry, today: date) -> ModelStatus:
    days_left = (e.retires_on - today).days if e.retires_on else None
    if e.retires_on and e.retires_on <= today:
        status = Status.REDIRECTED if e.redirects_to else Status.RETIRED
    else:
        status = Status.DEPRECATED
    return ModelStatus(
        model=model,
        status=status,
        provider=e.provider,
        deprecated_on=e.deprecated_on,
        retires_on=e.retires_on,
        replacement=e.replacement,
        redirects_to=e.redirects_to,
        notice_url=e.notice_url,
        days_left=days_left,
    )


def check(model: str, provider: str | None = None, *, today: date | None = None) -> ModelStatus:
    """Look up a model in the registry.

    >>> check("gpt-4o-2024-05-13").status
    <Status.RETIRED: 'retired'>

    An ID that looks like a model of a provider whose active models endofmodel tracks
    (Anthropic), but is on neither its active nor its deprecated list, returns
    ``Status.UNKNOWN``: possibly a typo, or a retirement missing from the data. Any other
    ID returns ``Status.ACTIVE`` (nothing announced), never ``None``.
    """
    registry = get_registry()
    entry = registry.lookup(model, provider)
    if entry is None:
        unknown_in = registry.unlisted_provider(model, provider)
        if unknown_in:
            return ModelStatus(model=model, status=Status.UNKNOWN, provider=unknown_in)
        return ModelStatus(model=model, status=Status.ACTIVE, provider=provider)
    return _status_from_entry(model, entry, today or date.today())


def assert_models_ok(
    models: Iterable[str],
    *,
    fail_under_days: int = 0,
    provider: str | None = None,
    today: date | None = None,
) -> list[ModelStatus]:
    """Startup / CI check. Raises :class:`ModelExpiringError` if any model is retired,
    redirected, or retires within ``fail_under_days`` days. Returns all statuses otherwise.
    """
    results = [check(m, provider, today=today) for m in models if m]
    problems = [
        r
        for r in results
        if r.status in (Status.RETIRED, Status.REDIRECTED)
        or (
            r.status is Status.DEPRECATED
            and r.days_left is not None
            and r.days_left <= fail_under_days
        )
    ]
    if problems:
        raise ModelExpiringError(problems)
    return results
