import json
from datetime import date

import pytest

import endofmodel
from endofmodel import guard, remote

# Fixture entries with far-past / far-future dates so tests never go stale.
FIXTURE = {
    "provider": "openai",
    "snapshot_date": "2026-01-01",
    "source_url": "https://example.com/openai-deprecations",
    "models": [
        {
            "ids": ["test-deprecated-model", "test-deprecated-model-2025-01-01"],
            "deprecated_on": "2026-01-01",
            "retires_on": "2999-01-01",
            "replacement": "test-new-model",
        },
        {
            "ids": ["test-retired-model"],
            "deprecated_on": "1999-01-01",
            "retires_on": "2000-01-01",
            "replacement": "test-new-model",
        },
        {
            "ids": ["test-tba-model"],
            "deprecated_on": "2026-01-01",
            "retires_on": None,
            "replacement": None,
        },
    ],
}
GEMINI_FIXTURE = {
    "provider": "gemini",
    "snapshot_date": "2026-01-01",
    "source_url": "https://example.com/gemini-deprecations",
    "models": [
        {
            "ids": ["test-gemini-old"],
            "deprecated_on": None,
            "retires_on": "2000-01-01",
            "replacement": "test-gemini-new",
            "redirects_to": "test-gemini-new",
        },
        {
            "ids": ["test-gemini-soon"],
            "deprecated_on": None,
            "retires_on": "2999-01-01",
            "replacement": "test-gemini-new",
        },
    ],
}
# A provider that also lists its active models and the shape of its IDs, so IDs on neither
# list come back as Status.UNKNOWN.
TESTCO_FIXTURE = {
    "provider": "testco",
    # The active list is only trusted while recent (registry.ACTIVE_LIST_FRESH): keep it today.
    "snapshot_date": date.today().isoformat(),
    "source_url": "https://example.com/testco-deprecations",
    "id_pattern": "testco-(?:alpha|beta)(?:[-.][a-z0-9]+)*",
    "active": ["testco-alpha-2", "testco-beta-1-20260101"],
    "models": [
        {
            "ids": ["testco-alpha-1"],
            "deprecated_on": "1999-01-01",
            "retires_on": "2000-01-01",
            "replacement": "testco-alpha-2",
        },
    ],
}


@pytest.fixture(autouse=True)
def fixture_registry(tmp_path, monkeypatch):
    (tmp_path / "zz-openai-test.json").write_text(json.dumps(FIXTURE))
    (tmp_path / "zz-gemini-test.json").write_text(json.dumps(GEMINI_FIXTURE))
    (tmp_path / "zz-testco-test.json").write_text(json.dumps(TESTCO_FIXTURE))
    monkeypatch.setenv("ENDOFMODEL_REGISTRY_DIR", str(tmp_path))
    # Never touch the network or the real cache folder from tests.
    monkeypatch.setenv("ENDOFMODEL_OFFLINE", "1")
    monkeypatch.setenv("ENDOFMODEL_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.delenv("ENDOFMODEL_AUTO_UPDATE", raising=False)
    remote.clear_memory()
    endofmodel.reload()
    guard.reset_seen()
    guard.clear_listeners()
    yield
    monkeypatch.delenv("ENDOFMODEL_REGISTRY_DIR")
    remote.clear_memory()
    endofmodel.reload()
    guard.reset_seen()
    guard.clear_listeners()


@pytest.fixture
def events():
    seen = []
    endofmodel.on_event(seen.append)
    return seen
