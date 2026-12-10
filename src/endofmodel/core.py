"""Public lookup API: ``check()`` and ``assert_models_ok()``."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import date
from enum import Enum

from .exceptions import ModelExpiringError
from .platforms import AZURE, BEDROCK, VERTEX, azure_id, bedrock_author, bedrock_id, vertex_id
from .registry import Entry, get_registry

BEDROCK_LIFECYCLE_URL = (
    "https://docs.aws.amazon.com/bedrock/latest/userguide/model-lifecycle-legacy.html"
)
VERTEX_LIFECYCLE_URL = (
    "https://docs.cloud.google.com/gemini/platform/models/deprecations/partner-models"
)
AZURE_LIFECYCLE_URL = (
    "https://learn.microsoft.com/en-us/azure/foundry/openai/concepts/model-retirement-schedule"
)
# name, lifecycle page
_PLATFORM_INFO = {
    BEDROCK: ("Amazon Bedrock", BEDROCK_LIFECYCLE_URL),
    VERTEX: ("Google Vertex AI", VERTEX_LIFECYCLE_URL),
    AZURE: ("Microsoft Foundry (Azure)", AZURE_LIFECYCLE_URL),
}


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
    note: str | None = None  # why an UNKNOWN status is unknown, when there is more to say

    @property
    def is_ok(self) -> bool:
        return self.status is Status.ACTIVE

    def describe(self) -> str:
        if self.status is Status.ACTIVE:
            return f"{self.model}: no deprecation announced"
        if self.status is Status.UNKNOWN and self.note:
            url = f" [{self.notice_url}]" if self.notice_url else ""
            return f"{self.model} ({self.provider}) is an unknown model ID: {self.note}.{url}"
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
    today = today or date.today()
    base = bedrock_id(model)
    if base is not None:
        author_provider, author_model = bedrock_author(base)
        return _check_platform(model, BEDROCK, base, author_provider, author_model, today)
    vertex = vertex_id(model, provider)
    if vertex is not None:
        return _check_platform(model, VERTEX, *vertex, today)
    azure = azure_id(model, provider)
    if azure is not None:
        return _check_platform(model, AZURE, *azure, today)
    registry = get_registry()
    entry = registry.lookup(model, provider)
    if entry is None:
        unknown_in = registry.unlisted_provider(model, provider, today)
        if unknown_in:
            return ModelStatus(model=model, status=Status.UNKNOWN, provider=unknown_in)
        return ModelStatus(model=model, status=Status.ACTIVE, provider=provider)
    return _status_from_entry(model, entry, today)


def _check_platform(
    model: str,
    platform: str,
    base: str,
    author_provider: str | None,
    author_model: str | None,
    today: date,
) -> ModelStatus:
    """Amazon Bedrock and Google Vertex AI set their own retirement dates, which can differ
    from the model author's (Claude Sonnet 4.5: Anthropic 2026-11-30, Bedrock 2027-04-08;
    Claude 3 Haiku: Anthropic 2026-04-20, Vertex 2026-08-23). So the platform's schedule
    decides. With no platform record, the author's schedule is only used to say "active" or
    to explain an UNKNOWN: it never makes a platform model retired on its own. Azure
    deployment names unknown to the author are left alone."""
    platform_name, lifecycle_url = _PLATFORM_INFO[platform]
    author = check(author_model, author_provider, today=today) if author_provider else None
    entry = get_registry().platform_entry(platform, base)
    if entry is not None:
        status = _status_from_entry(model, entry, today)
        if not status.replacement and author and author.replacement:
            status = replace(status, replacement=author.replacement)
        return status
    if platform == AZURE and author is not None and author.status is Status.UNKNOWN:
        # Azure deployment names are user-chosen; only names the author's registry knows
        # are confirmed model IDs.
        author = None
    if author is None or author.status is Status.ACTIVE:
        return ModelStatus(model=model, status=Status.ACTIVE, provider=platform)
    if platform == AZURE and author.status is Status.UNKNOWN:
        # Azure calls models by deployment names the user picks ("claude-prod-1"): a name the
        # author doesn't know is a custom name, not a typo of a model ID. Say nothing.
        return ModelStatus(model=model, status=Status.ACTIVE, provider=platform)
    if author.status is Status.UNKNOWN:
        note = (
            f"it looks like {author_provider}'s {author_model}, which is not on "
            f"{author_provider}'s list of active or deprecated models; check it for a typo"
        )
    else:
        when = "retired" if author.status in (Status.RETIRED, Status.REDIRECTED) else "deprecated"
        date_ = author.retires_on or author.deprecated_on
        note = (
            f"{author_provider} {when} {author_model}"
            + (f" (retirement {date_})" if date_ else "")
            + f", but {platform_name} sets its own dates and endofmodel has no "
            f"{platform_name} record for this ID"
        )
    return ModelStatus(
        model=model,
        status=Status.UNKNOWN,
        provider=platform,
        replacement=author.replacement,
        notice_url=lifecycle_url,
        note=note,
    )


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
