"""OpenRouter's full model list and its safety limits (scripts.sync.openrouter)."""

import json
from datetime import date

from scripts.sync import openrouter as sync_openrouter

TODAY = date(2026, 12, 10)


def _or_dir(tmp_path, active, models=()):
    d = tmp_path / "or-data"
    d.mkdir()
    doc = {
        "provider": "openrouter",
        "snapshot_date": "2026-12-01",
        "source_url": "https://openrouter.ai/models",
        "active": active,
        "models": list(models),
    }
    (d / "openrouter.json").write_text(json.dumps(doc))
    return d


def test_openrouter_catalog_lists_every_model_and_retires_vanished_ones(tmp_path):
    active = [f"vendor/m{i}" for i in range(20)]
    d = _or_dir(tmp_path, active)
    api = [{"id": f"vendor/m{i}"} for i in range(1, 20)] + [
        {"id": "vendor/new"},
        {"id": "vendor/new:free"},
    ]
    report = sync_openrouter.Report()
    sync_openrouter.sync_catalog(api, d, TODAY, report)
    doc = json.loads((d / "openrouter.json").read_text())
    assert "vendor/new" in doc["active"] and "vendor/new:free" not in doc["active"]
    assert "vendor/m0" not in doc["active"]
    gone = [e for e in doc["models"] if e["ids"] == ["vendor/m0"]]
    assert gone and gone[0]["retires_on"] == TODAY.isoformat()
    assert report.catalog_added == ["vendor/new"] and report.catalog_removed == ["vendor/m0"]


def test_openrouter_catalog_refuses_a_mass_disappearance(tmp_path):
    active = [f"vendor/m{i}" for i in range(100)]
    d = _or_dir(tmp_path, active)
    report = sync_openrouter.Report()
    sync_openrouter.sync_catalog([{"id": "vendor/m1"}], d, TODAY, report)
    doc = json.loads((d / "openrouter.json").read_text())
    assert doc["active"] == active and doc["models"] == []  # nothing applied
    assert "HOLD" in report.to_markdown(TODAY)


def test_refused_openrouter_response_writes_nothing_and_holds(tmp_path, monkeypatch):
    active = [f"vendor/m{i}" for i in range(100)]
    d = _or_dir(tmp_path, active)
    before = {p.name: p.read_text() for p in d.glob("*.json")}
    # A truncated response: one model left, but with an expiry date for a new provider.
    api = [{"id": "vendor/m1", "expiration_date": "2027-01-01"}]
    report = sync_openrouter.sync(api, d, TODAY)
    assert report.catalog_blocked and report.files == []
    assert {p.name: p.read_text() for p in d.glob("*.json")} == before  # no file touched

    raw = tmp_path / "api.json"
    raw.write_text(json.dumps({"data": api}))
    out = tmp_path / "gh-output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    sync_openrouter.main(["--input", str(raw), "--data-dir", str(d), "--github-output"])
    assert out.read_text() == "hold=true\n"


def test_openrouter_sync_never_writes_hand_curated_files(tmp_path):
    d = _or_dir(tmp_path, ["vendor/m0"])
    curated = {
        "provider": "bedrock",
        "snapshot_date": "2026-12-09",
        "source_url": "https://docs.aws.amazon.com/bedrock/",
        "models": [
            {"ids": ["b"], "deprecated_on": None, "retires_on": "2027-01-01", "replacement": None}
        ],
    }
    (d / "bedrock.json").write_text(json.dumps(curated))
    sync_openrouter.sync([{"id": "vendor/m0"}], d, TODAY)
    assert json.loads((d / "bedrock.json").read_text()) == curated
    assert "bedrock" in sync_openrouter.hand_curated(d)


def test_providers_with_an_official_page_are_not_synced_from_openrouter():
    # OpenRouter's date is when its hosts leave: it dated ling-3.2-flash 2027-01-04 while
    # Ant Ling still listed the model as stable.
    curated = sync_openrouter.hand_curated(sync_openrouter.DATA_DIR)
    assert {"inclusionai", "recraft", "thinkingmachines"} <= curated
