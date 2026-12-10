"""Users who call models through OpenRouter get OpenRouter's own retirement schedule."""

import json
from datetime import date

import httpx
import pytest

import endofmodel
from endofmodel import DeprecatedModelWarning, RetiredModelWarning, Status, check, scan

OR_FIXTURE = {
    "provider": "openrouter",
    "snapshot_date": "2026-01-01",
    "source_url": "https://openrouter.ai/models",
    "models": [
        {
            # OpenRouter drops it earlier than OpenAI's own date (2999-01-01 in conftest)
            "ids": ["openai/test-deprecated-model"],
            "deprecated_on": None,
            "retires_on": "2998-01-01",
            "replacement": None,
        },
        {
            # a variant only OpenRouter has
            "ids": ["openai/test-or-only-model"],
            "deprecated_on": None,
            "retires_on": "2000-01-01",
            "replacement": None,
        },
    ],
}


ANTHROPIC_FIXTURE = {
    "provider": "anthropic",
    "snapshot_date": "2026-01-01",
    "source_url": "https://example.com/anthropic-deprecations",
    "models": [
        {
            "ids": ["claude-test-4-5-20250101"],
            "deprecated_on": "2026-01-01",
            "retires_on": "2999-01-01",
            "replacement": "claude-test-5",
        },
        {
            "ids": ["claude-test-3-5-haiku-20240101"],
            "deprecated_on": "1999-01-01",
            "retires_on": "2000-01-01",
            "replacement": "claude-test-5",
        },
    ],
}


@pytest.fixture(autouse=True)
def openrouter_registry(fixture_registry, tmp_path):
    (tmp_path / "zz-openrouter-test.json").write_text(json.dumps(OR_FIXTURE))
    (tmp_path / "zz-anthropic-test.json").write_text(json.dumps(ANTHROPIC_FIXTURE))
    endofmodel.reload()


@pytest.mark.parametrize(
    "model, provider",
    [
        ("openai/test-deprecated-model", "openrouter"),
        ("openrouter/openai/test-deprecated-model", None),  # LiteLLM style
        ("openai/test-deprecated-model:batch", "openrouter"),  # variant suffix
        ("OpenAI/Test-Deprecated-Model", "OpenRouter"),
    ],
)
def test_openrouter_schedule_wins_when_called_through_openrouter(model, provider):
    s = check(model, provider)
    assert s.provider == "openrouter"
    assert s.retires_on == date(2998, 1, 1)
    assert s.replacement == "test-new-model"  # borrowed from OpenAI's entry
    assert "via OpenRouter" in s.describe()


def test_direct_callers_still_get_the_provider_schedule():
    for model in ("test-deprecated-model", "openai/test-deprecated-model"):
        s = check(model)
        assert s.provider == "openai"
        assert s.retires_on == date(2999, 1, 1)


def test_author_schedule_does_not_apply_through_openrouter():
    # Retirements are per platform: OpenRouter may keep serving a model through another
    # host after its author retires it, so with no OpenRouter date it is not retired there.
    assert check("openai/test-retired-model", "openai").status is Status.RETIRED
    s = check("openai/test-retired-model", "openrouter")
    assert s.status is not Status.RETIRED
    assert s.provider != "openai"


def test_openrouter_only_model_found_without_provider():
    s = check("openai/test-or-only-model")
    assert s.status is Status.RETIRED
    assert s.provider == "openrouter"
    assert check("test-or-only-model").status is Status.ACTIVE  # bare ID is ambiguous


def test_unlisted_openrouter_model_is_unknown_while_the_list_is_fresh():
    from datetime import timedelta

    from endofmodel.registry import get_registry

    listed_on = get_registry()._openrouter_listed_on
    fresh, stale = listed_on + timedelta(days=1), listed_on + timedelta(days=30)
    assert check("someone/brand-new-model", "openrouter", today=fresh).status is Status.UNKNOWN
    assert check("openrouter/openai/gpt-5.6-sool", today=fresh).status is Status.UNKNOWN
    # Listed, in OpenRouter's spelling or the author's dashed one, with or without a variant.
    for model in (
        "openrouter/anthropic/claude-opus-5.5",
        "openrouter/anthropic/claude-opus-5-5:free",
    ):
        assert check(model, today=fresh).status is Status.ACTIVE, model
    # A month-old list can't tell a typo from a model released since: no warning.
    assert check("someone/brand-new-model", "openrouter", today=stale).is_ok
    # The sync is weekly and merged by hand: a 10-day-old list still counts, 15 days doesn't.
    ten, fifteen = listed_on + timedelta(days=10), listed_on + timedelta(days=15)
    assert check("someone/brand-new-model", "openrouter", today=ten).status is Status.UNKNOWN
    assert check("someone/brand-new-model", "openrouter", today=fifteen).is_ok


def test_guard_uses_openrouter_schedule_for_openrouter_host(events):
    def handle(request):
        return httpx.Response(200, json={"model": json.loads(request.content)["model"]})

    client = endofmodel.http_client(transport=httpx.MockTransport(handle))
    url = "https://openrouter.ai/api/v1/chat/completions"
    with pytest.warns(DeprecatedModelWarning, match="via OpenRouter"):
        client.post(url, json={"model": "openai/test-deprecated-model", "messages": []})
    with pytest.warns(RetiredModelWarning, match="test-or-only-model"):
        client.post(url, json={"model": "openai/test-or-only-model", "messages": []})
    assert [e.status.provider for e in events] == ["openrouter", "openrouter"]


def test_scan_finds_openrouter_ids(tmp_path_factory):
    proj = tmp_path_factory.mktemp("orproj")
    (proj / "a.py").write_text(
        'A = "openai/test-or-only-model"\nB = "openrouter/openai/test-deprecated-model"\n'
    )
    got = {(f.line, f.status.provider, f.status.retires_on) for f in scan(proj)}
    assert (1, "openrouter", date(2000, 1, 1)) in got
    assert (2, "openrouter", date(2998, 1, 1)) in got


@pytest.mark.parametrize(
    "model, provider",
    [
        ("anthropic/claude-test-4.5", None),  # OpenRouter's spelling, called directly
        ("claude-test-4-5", None),  # Anthropic's own undated alias
        ("claude-test-4-5-20250101", None),
    ],
)
def test_anthropic_ids_resolve_from_openrouter_spelling(model, provider):
    s = check(model, provider)
    assert s.provider == "anthropic"
    assert s.retires_on == date(2999, 1, 1)
    assert s.replacement == "claude-test-5"


def test_anthropic_version_in_middle_of_id():
    assert check("anthropic/claude-test-3.5-haiku").status is Status.RETIRED


def test_author_date_is_not_borrowed_through_openrouter():
    # Anthropic retires claude-test-4.5 in 2999; OpenRouter has no date for it. Through
    # OpenRouter it is neither deprecated nor retired. (It is UNKNOWN here only because
    # the fixture's OpenRouter list doesn't include it.)
    for model, provider in [
        ("anthropic/claude-test-4.5", "openrouter"),
        ("openrouter/anthropic/claude-test-4.5", None),
    ]:
        s = check(model, provider)
        assert s.status not in (Status.DEPRECATED, Status.RETIRED, Status.REDIRECTED), model
        assert s.provider == "openrouter" and s.retires_on is None, model


def test_no_prefix_collisions_between_versions():
    # "claude-test-4" is a different model from claude-test-4-5-*: it must not pick up that
    # schedule. (It is on no Anthropic list either, so it is unknown rather than active.)
    assert check("anthropic/claude-test-4", "openrouter").status is Status.UNKNOWN
    assert check("claude-test-4").status is Status.UNKNOWN


def test_openai_undated_aliases_are_not_derived():
    # "test-deprecated-model-2025-01-01" style IDs stay explicit-only for OpenAI
    from endofmodel.registry import derived_aliases

    assert derived_aliases("openai", "gpt-4o-20240513") == ()
    assert derived_aliases("anthropic", "claude-opus-4-1-20250805") == (
        "claude-opus-4-1",
        "claude-opus-4.1",
    )


def test_scan_finds_openrouter_spelled_anthropic_ids(tmp_path_factory):
    proj = tmp_path_factory.mktemp("orproj2")
    (proj / "a.py").write_text('MODEL = "anthropic/claude-test-3.5-haiku"\n')
    findings = scan(proj)
    assert [(f.line, f.status.provider) for f in findings] == [(1, "anthropic")]
