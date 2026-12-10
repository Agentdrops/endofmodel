"""Anthropic Models API sync (scripts.sync.anthropic): manual use, needs an API key."""

import copy
import json
from datetime import date

from scripts.sync import anthropic as sync_anthropic

TODAY = date(2026, 12, 10)


def anthropic_doc():
    return {
        "provider": "anthropic",
        "snapshot_date": "2026-01-01",
        "source_url": "https://example.com",
        "active": ["claude-opus-5-5", "claude-sonnet-4-5-20250929"],
        "models": [
            {
                "ids": ["claude-opus-4-5-20251101", "claude-opus-4-5"],
                "deprecated_on": "2026-11-23",
                "retires_on": "2027-01-22",
                "replacement": "claude-opus-5-5",
            }
        ],
    }


def model(mid, lifecycle="active", deprecated=None, retires=None):
    return {
        "id": mid,
        "lifecycle": lifecycle,
        "deprecated_at": deprecated and f"{deprecated}T00:00:00Z",
        "retires_at": retires and f"{retires}T00:00:00Z",
    }


def test_anthropic_sync_adds_updates_and_moves_off_active():
    doc = anthropic_doc()
    api = [
        model("claude-opus-5-5"),
        model("claude-fable-6"),  # new active model
        model("claude-opus-4-5-20251101", "deprecated", "2026-11-23", "2027-02-22"),
        model("claude-sonnet-4-5-20250929", "retired", "2026-09-30", "2026-11-30"),
    ]
    report = sync_anthropic.sync(doc, api, TODAY)

    opus45 = doc["models"][0]
    assert opus45["retires_on"] == "2027-02-22"  # date updated
    assert opus45["replacement"] == "claude-opus-5-5"  # hand-added field kept
    assert opus45["ids"] == ["claude-opus-4-5-20251101", "claude-opus-4-5"]
    sonnet = next(e for e in doc["models"] if "claude-sonnet-4-5-20250929" in e["ids"])
    assert sonnet["retires_on"] == "2026-11-30" and sonnet["replacement"] is None
    assert doc["active"] == ["claude-fable-6", "claude-opus-5-5"]
    assert report.added == [("claude-sonnet-4-5-20250929", "retired", "2026-11-30")]
    assert report.active_added == ["claude-fable-6"]
    assert report.active_removed == ["claude-sonnet-4-5-20250929"]
    assert doc["snapshot_date"] == TODAY.isoformat()


def test_anthropic_sync_never_deletes_and_is_idempotent():
    doc = anthropic_doc()
    sync_anthropic.sync(doc, [model("claude-opus-5-5")], TODAY)  # API "forgot" opus 4.5
    assert doc["models"][0]["ids"][0] == "claude-opus-4-5-20251101"
    assert "claude-sonnet-4-5-20250929" in doc["active"]  # not dropped for being unlisted
    before = copy.deepcopy(doc)
    report = sync_anthropic.sync(doc, [model("claude-opus-5-5")], TODAY)
    assert not report.changed and doc == before


def test_anthropic_sync_flags_what_it_cannot_decide():
    doc = anthropic_doc()
    api = [
        model("claude-2.0", "retired", "2025-01-21", None),
        model("claude-x-1", "deprecated", "2026-01-01", "2026-06-01"),  # overdue
        model("claude-opus-4-5-20251101"),  # active per API, deprecated in our data
    ]
    report = sync_anthropic.sync(doc, api, TODAY)
    reasons = dict(report.attention)
    assert "no retirement date" in reasons["claude-2.0"]
    assert "overdue" in reasons["claude-x-1"]
    assert "active" in reasons["claude-opus-4-5-20251101"]
    assert "Needs a human" in report.markdown()


def test_anthropic_sync_cli_with_saved_response(tmp_path, capsys):
    data = tmp_path / "anthropic.json"
    data.write_text(json.dumps(anthropic_doc()))
    saved = tmp_path / "models.json"
    saved.write_text(
        json.dumps(
            {"data": [model("claude-3-haiku-20240307", "retired", "2026-02-19", "2026-04-20")]}
        )
    )
    assert sync_anthropic.main(["--input", str(saved), "--data-file", str(data)]) == 0
    written = json.loads(data.read_text())
    assert any("claude-3-haiku-20240307" in e["ids"] for e in written["models"])
    assert "claude-3-haiku-20240307" in capsys.readouterr().out


def test_anthropic_sync_without_key_skips(tmp_path, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    out = tmp_path / "r.md"
    assert sync_anthropic.main(["--report", str(out)]) == 0
    assert "Skipped" in out.read_text()
