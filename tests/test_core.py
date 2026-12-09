from datetime import date

import pytest

import endofmodel
from endofmodel import ModelExpiringError, Status, check


def test_unknown_model_is_active():
    s = check("definitely-not-a-model")
    assert s.status is Status.ACTIVE
    assert s.is_ok
    assert "no deprecation" in s.describe()


def test_deprecated_model():
    s = check("test-deprecated-model")
    assert s.status is Status.DEPRECATED
    assert s.replacement == "test-new-model"
    assert s.retires_on == date(2999, 1, 1)
    assert s.days_left > 0
    assert "test-new-model" in s.describe()


def test_alias_resolves_to_same_entry():
    assert check("test-deprecated-model-2025-01-01").retires_on == date(2999, 1, 1)


def test_retired_model():
    s = check("test-retired-model")
    assert s.status is Status.RETIRED
    assert s.days_left < 0
    assert "no longer works" in s.describe()


def test_redirected_model():
    s = check("test-gemini-old")
    assert s.status is Status.REDIRECTED
    assert s.redirects_to == "test-gemini-new"
    assert "silently" in s.describe()


def test_retirement_not_announced():
    s = check("test-tba-model")
    assert s.status is Status.DEPRECATED
    assert s.days_left is None
    assert "not announced" in s.describe()


@pytest.mark.parametrize(
    "name",
    [
        "TEST-DEPRECATED-MODEL",
        "  test-deprecated-model ",
        "openai/test-deprecated-model",
    ],
)
def test_normalization(name):
    assert check(name).status is Status.DEPRECATED


def test_gemini_models_prefix():
    assert check("models/test-gemini-soon").provider == "gemini"


def test_today_override_flips_status():
    assert check("test-deprecated-model", today=date(2999, 1, 2)).status is Status.RETIRED
    assert check("test-deprecated-model", today=date(2998, 12, 31)).days_left == 1


def test_assert_models_ok_passes():
    results = endofmodel.assert_models_ok(["test-deprecated-model", "unknown", ""])
    assert len(results) == 2


def test_assert_models_ok_fails_on_retired():
    with pytest.raises(ModelExpiringError) as exc:
        endofmodel.assert_models_ok(["test-retired-model", "unknown"])
    assert [p.model for p in exc.value.problems] == ["test-retired-model"]


def test_assert_models_ok_window():
    with pytest.raises(ModelExpiringError):
        endofmodel.assert_models_ok(
            ["test-deprecated-model"], fail_under_days=10, today=date(2998, 12, 25)
        )


def test_real_registry_smoke():
    # a few real entries from the bundled snapshot (dates are fixed in the data)
    assert check("gpt-4o-2024-05-13", today=date(2026, 12, 2)).status is Status.RETIRED
    s = check("claude-opus-4-5-20251101", today=date(2026, 12, 2))
    assert s.status is Status.DEPRECATED and s.replacement == "claude-opus-5-5"
    assert check("gemini-2.5-pro", today=date(2026, 12, 2)).status is Status.REDIRECTED


@pytest.mark.parametrize(
    "model, replacement",
    [
        ("claude-3-5-sonnet-20240620", "claude-sonnet-5-5"),
        ("claude-3-5-sonnet-20241022", "claude-sonnet-5-5"),
        ("claude-3-opus-20240229", "claude-opus-4-8"),
        ("claude-3-sonnet-20240229", "claude-sonnet-5-5"),
        ("claude-2.1", "claude-opus-4-8"),
        ("claude-2.0", "claude-opus-4-8"),
        ("claude-instant-1.2", "claude-haiku-4-5-20251001"),
        ("claude-1.3", "claude-haiku-4-5-20251001"),
    ],
)
def test_legacy_claude_models_are_retired(model, replacement):
    # from the "Deprecation history" section of Anthropic's model deprecations page
    s = check(model, today=date(2026, 12, 9))
    assert s.status is Status.RETIRED and s.provider == "anthropic"
    assert s.replacement == replacement
