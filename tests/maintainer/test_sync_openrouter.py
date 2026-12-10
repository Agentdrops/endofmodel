import json
from datetime import date

import pytest

from scripts.common import ROOT
from scripts.sync import openrouter as sync_mod

TODAY = date(2026, 6, 1)


def m(model_id, exp=None):
    return {"id": model_id, "expiration_date": exp}


@pytest.fixture
def data_dir(tmp_path):
    tmp_path = tmp_path / "data"  # conftest drops registry fixtures into tmp_path itself
    tmp_path.mkdir()
    (tmp_path / "schema.json").write_text("{}")
    (tmp_path / "openai.json").write_text(
        json.dumps(
            {
                "provider": "openai",
                "snapshot_date": "2026-01-01",
                "source_url": "https://example.com",
                "models": [
                    {
                        "ids": ["gpt-old"],
                        "deprecated_on": None,
                        "retires_on": "2026-12-11",
                        "replacement": None,
                    }
                ],
            }
        )
    )
    return tmp_path


def native(rows):
    """Report rows for per-provider files, ignoring the parallel openrouter.json rows."""
    return [r for r in rows if r[0] != "openrouter"]


def read(data_dir, provider):
    return json.loads((data_dir / f"{provider}.json").read_text())


def test_provider_mapping():
    assert sync_mod.provider_for("mistralai") == "mistral"
    assert sync_mod.provider_for("google") == "gemini"
    assert sync_mod.provider_for("~openai") is None
    assert sync_mod.provider_for("openrouter") is None
    assert sync_mod.provider_for("Some_Lab") == "some-lab"


def test_new_provider_file_created_with_both_id_forms(data_dir):
    models = [
        m("mistralai/mistral-old", "2026-09-30"),
        m("mistralai/mistral-old:free", "2026-09-01"),  # earliest variant wins
        m("mistralai/mistral-new"),  # healthy: not recorded
    ]
    report = sync_mod.sync(models, data_dir, TODAY)
    doc = read(data_dir, "mistral")
    assert doc["provider"] == "mistral"
    assert doc["snapshot_date"] == "2026-06-01"
    assert [e["ids"] for e in doc["models"]] == [["mistral-old", "mistralai/mistral-old"]]
    assert doc["models"][0]["retires_on"] == "2026-09-01"
    assert native(report.added) == [("mistral", "mistral-old", "2026-09-01")]


def test_curated_files_never_written(data_dir):
    before = (data_dir / "openai.json").read_text()
    report = sync_mod.sync(
        [m("openai/gpt-old", "2026-12-31"), m("openai/gpt-x", "2026-10-01")], data_dir, TODAY
    )
    assert (data_dir / "openai.json").read_text() == before
    assert ("openai", "openai/gpt-old", "2026-12-31", "2026-12-11") in report.curated
    assert ("openai", "openai/gpt-x", "2026-10-01", None) in report.curated
    assert {r[0] for r in report.added} == {"openrouter"}  # only openrouter.json


def test_curated_matches_dotted_and_dated_ids(data_dir):
    (data_dir / "anthropic.json").write_text(
        json.dumps(
            {
                "provider": "anthropic",
                "snapshot_date": "2026-01-01",
                "source_url": "https://example.com",
                "models": [
                    {
                        "ids": ["claude-sonnet-4-5-20250929"],
                        "deprecated_on": None,
                        "retires_on": "2026-12-01",
                        "replacement": None,
                    }
                ],
            }
        )
    )
    report = sync_mod.sync([m("anthropic/claude-sonnet-4.5", "2026-12-01")], data_dir, TODAY)
    assert report.curated == []


def test_update_keeps_manual_fields_and_never_deletes(data_dir):
    sync_mod.sync([m("z-ai/glm-a", "2026-09-01"), m("z-ai/glm-b", "2026-10-01")], data_dir, TODAY)
    doc = read(data_dir, "zai")
    doc["models"][0]["replacement"] = "glm-c"
    (data_dir / "zai.json").write_text(sync_mod.dump(doc))

    # glm-a moves, glm-b vanishes from OpenRouter
    report = sync_mod.sync([m("z-ai/glm-a", "2026-11-01")], data_dir, date(2026, 7, 1))
    doc = read(data_dir, "zai")
    by_id = {e["ids"][0]: e for e in doc["models"]}
    assert by_id["glm-a"]["retires_on"] == "2026-11-01"
    assert by_id["glm-a"]["replacement"] == "glm-c"
    assert "glm-b" in by_id
    assert native(report.changed) == [("zai", "glm-a", "2026-09-01", "2026-11-01")]
    assert native(report.unlisted) == [("zai", "glm-b", "2026-10-01")]


def test_reprieve_is_reported_not_applied(data_dir):
    sync_mod.sync([m("z-ai/glm-a", "2026-09-01")], data_dir, TODAY)
    report = sync_mod.sync([m("z-ai/glm-a")], data_dir, TODAY)
    assert read(data_dir, "zai")["models"][0]["retires_on"] == "2026-09-01"
    assert native(report.unscheduled) == [("zai", "glm-a", "2026-09-01")]


def test_no_churn_when_nothing_changed(data_dir):
    models = [m("z-ai/glm-a", "2026-09-01")]
    sync_mod.sync(models, data_dir, TODAY)
    before = (data_dir / "zai.json").read_text()
    report = sync_mod.sync(models, data_dir, date(2026, 6, 2))
    assert (data_dir / "zai.json").read_text() == before  # snapshot_date not bumped
    assert report.files == []
    assert "No changes." in report.to_markdown(TODAY)


def test_dry_run_writes_nothing(data_dir):
    report = sync_mod.sync([m("z-ai/glm-a", "2026-09-01")], data_dir, TODAY, write=False)
    assert not (data_dir / "zai.json").exists()
    assert report.added


def test_generated_file_passes_schema_and_registry(data_dir, monkeypatch):
    jsonschema = pytest.importorskip("jsonschema")
    import endofmodel

    schema_path = ROOT / "src/endofmodel/data/schema.json"
    sync_mod.sync([m("mistralai/mistral-old", "2000-01-01")], data_dir, TODAY)
    doc = read(data_dir, "mistral")
    jsonschema.validate(doc, json.loads(schema_path.read_text()))

    (data_dir / "schema.json").unlink()
    monkeypatch.setenv("ENDOFMODEL_REGISTRY_DIR", str(data_dir))
    endofmodel.reload()
    for name in ("mistral-old", "mistralai/mistral-old"):
        s = endofmodel.check(name)
        assert s.status is endofmodel.Status.RETIRED, name
        assert s.provider == "mistral"


def test_cli_reads_input_file(data_dir, tmp_path):
    (data_dir / "unrelated.json").write_text("[]")  # stray files are ignored
    src = tmp_path / "models.json"
    src.write_text(json.dumps({"data": [m("x-ai/grok-old", "2026-09-01")]}))
    out = tmp_path / "report.md"
    rc = sync_mod.main(["--input", str(src), "--data-dir", str(data_dir), "--report", str(out)])
    assert rc == 0
    assert read(data_dir, "xai")["models"][0]["ids"][0] == "grok-old"
    assert "grok-old" in out.read_text()


def test_openrouter_file_covers_every_author_with_full_ids(data_dir):
    report = sync_mod.sync(
        [
            m("openai/gpt-old", "2026-12-31"),
            m("openai/gpt-old:batch", "2026-12-31"),
            m("z-ai/glm-a", "2026-09-01"),
            m("~openai/gpt-latest", "2026-09-01"),  # floating alias: skipped
            m("openai/gpt-new"),
        ],
        data_dir,
        TODAY,
    )
    doc = read(data_dir, "openrouter")
    assert [e["ids"] for e in doc["models"]] == [["z-ai/glm-a"], ["openai/gpt-old"]]
    assert ("openrouter", "openai/gpt-old", "2026-12-31") in report.added
    assert ("zai", "glm-a", "2026-09-01") in report.added


def test_curated_check_does_not_confuse_versions(data_dir):
    (data_dir / "anthropic.json").write_text(
        json.dumps(
            {
                "provider": "anthropic",
                "snapshot_date": "2026-01-01",
                "source_url": "https://example.com",
                "models": [
                    {
                        "ids": ["claude-opus-4-5-20251101"],
                        "deprecated_on": None,
                        "retires_on": "2027-01-22",
                        "replacement": None,
                    }
                ],
            }
        )
    )
    report = sync_mod.sync(
        [m("anthropic/claude-opus-4.5", "2027-01-22"), m("anthropic/claude-opus-4", "2026-12-01")],
        data_dir,
        TODAY,
    )
    # 4.5 agrees; 4 is a different model, not a prefix match of 4-5
    assert report.curated == [("anthropic", "anthropic/claude-opus-4", "2026-12-01", None)]


def test_unchanged_model_list_date_is_refreshed_every_few_days(data_dir):
    # endofmodel trusts the list for 14 days: refresh its date before then, but not on every run.
    models = [m("z-ai/glm-a", "2026-09-01")]
    sync_mod.sync(models, data_dir, TODAY)
    listed_on = lambda: json.loads((data_dir / "openrouter.json").read_text())["snapshot_date"]  # noqa: E731
    assert sync_mod.sync(models, data_dir, date(2026, 6, 3)).files == []
    assert listed_on() == TODAY.isoformat()
    report = sync_mod.sync(models, data_dir, date(2026, 6, 4))
    assert report.files == ["openrouter.json"] and listed_on() == "2026-06-04"
    md = report.to_markdown(date(2026, 6, 4))
    assert "date was refreshed" in md and "No changes." not in md
    assert sync_mod.REFRESH_LIST_AFTER_DAYS < 7  # refreshed well within the 14-day limit


def test_date_kept_only_when_every_endpoint_leaves(data_dir):
    # Retirements are per platform: openai/gpt-5 stays on OpenRouter through Azure after
    # OpenAI's endpoint goes, so OpenRouter itself isn't retiring it.
    pages = {
        "openai/gpt-5": [None, "2026-12-11"],  # one provider stays
        "openai/o3": ["2026-12-11", "2026-12-11"],  # every provider leaves
        "mistralai/mistral-old": None,  # page unreadable: trust the API
    }
    models = [
        m("openai/gpt-5", "2026-12-11"),
        m("openai/o3", "2026-12-11"),
        m("mistralai/mistral-old", "2026-09-30"),
    ]
    report = sync_mod.sync(models, data_dir, TODAY, endpoints=pages.get)
    ours = {e["ids"][0]: e["retires_on"] for e in read(data_dir, "openrouter")["models"]}
    assert ours == {"openai/o3": "2026-12-11", "mistralai/mistral-old": "2026-09-30"}
    assert report.partly_leaving == [("openai/gpt-5", "2026-12-11")]
    assert "only some providers leave" in report.to_markdown(TODAY)


def test_endpoint_dates_reads_escaped_page_data(monkeypatch):
    page = (
        r"{\"deprecation_date\":null,\"variant_deprecation_date\":\"2026-01-01\"},"
        r"{\"x\":1,\"deprecation_date\":\"2026-12-11T13:00:00.000Z\"}"
    )
    monkeypatch.setattr(sync_mod, "http_get", lambda url: (page, "text/html"))
    assert sync_mod.endpoint_dates("openai/gpt-5") == [None, "2026-12-11"]

    def offline(url):
        raise OSError("down")

    monkeypatch.setattr(sync_mod, "http_get", offline)
    assert sync_mod.endpoint_dates("openai/gpt-5") is None


def test_openrouter_retires_on_the_last_endpoint_date():
    report = sync_mod.Report()
    found = {("liquid", "liquid", "d1"): "2026-12-11"}
    pages = {"liquid/d1": ["2026-12-11", "2027-01-31"]}.get
    schedule, partly = sync_mod.openrouter_schedule(found, pages, report)
    assert schedule == {("liquid", "d1"): "2027-01-31"} and not partly


def test_partly_leaving_keeps_the_author_date_and_clears_openrouters(data_dir):
    # A date recorded before the endpoint check existed must go from openrouter.json, while
    # the author's own file (generated from OpenRouter) keeps the API date.
    (data_dir / "openrouter.json").write_text(
        sync_mod.dump(
            {
                "provider": "openrouter",
                "snapshot_date": "2026-01-01",
                "source_url": sync_mod.SOURCE_URL,
                "models": [
                    {
                        "ids": ["acme/model-x"],
                        "deprecated_on": None,
                        "retires_on": "2026-12-11",
                        "replacement": None,
                        "notice_url": "https://openrouter.ai/acme/model-x",
                    }
                ],
            }
        )
    )
    models = [m("acme/model-x", "2026-12-11")]
    report = sync_mod.sync(
        models, data_dir, TODAY, endpoints={"acme/model-x": [None, "2026-12-11"]}.get
    )
    assert not report.catalog_blocked, report.catalog_blocked
    assert [e["ids"] for e in read(data_dir, "openrouter")["models"]] == []
    assert read(data_dir, "acme")["models"][0]["retires_on"] == "2026-12-11"
    assert report.cleared == [("openrouter", "acme/model-x", "2026-12-11")]
    assert "Removed: dates that no longer apply" in report.to_markdown(TODAY)


def test_partly_leaving_alone_is_not_reported_as_no_changes():
    report = sync_mod.Report(partly_leaving=[("acme/model-x", "2026-12-11")])
    assert "No changes." not in report.to_markdown(TODAY)
