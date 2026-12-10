"""The weekly sync helpers: Anthropic Models API sync, safety rules, deprecations.info check."""

import copy
import importlib.util
import json
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / f"scripts/{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod  # dataclasses need the module registered
    spec.loader.exec_module(mod)
    return mod


sync_anthropic = _load("sync_anthropic")
data_guard = _load("data_guard")
crosscheck = _load("crosscheck")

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


# ------------------------------------------------------------------ sync_anthropic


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


# ------------------------------------------------------------------ data_guard


def doc(provider, *entries):
    return {
        "provider": provider,
        "models": [{"ids": list(ids), "retires_on": r} for ids, r in entries],
    }


def test_guard_passes_additions_and_later_dates():
    before = {"openai.json": doc("openai", (["gpt-a"], "2026-12-01"))}
    after = {
        "openai.json": doc("openai", (["gpt-a"], "2027-01-01"), (["gpt-b"], "2027-02-01")),
        "new.json": doc("new", (["x"], None)),
    }
    f = data_guard.compare(before, after)
    assert not f.hold and "All passed" in f.markdown()


def test_guard_holds_disappeared_earlier_shrunk_and_removed():
    before = {
        "openai.json": doc("openai", (["gpt-a"], "2026-12-01"), (["gpt-b", "gpt-b-1"], None)),
        "mistral.json": doc("mistral", (["m"], None)),
    }
    after = {"openai.json": doc("openai", (["gpt-a"], "2026-11-01"))}
    f = data_guard.compare(before, after)
    assert f.hold
    assert f.removed_files == ["mistral.json"]
    assert f.shrank == [("openai", 2, 1)]
    assert f.disappeared == [("openai", "gpt-b"), ("openai", "gpt-b-1")]
    assert f.earlier == [("openai", "gpt-a", "2026-12-01", "2026-11-01")]
    assert f.markdown().startswith("## HOLD")


def test_guard_cli_compares_folders(tmp_path, monkeypatch):
    import shutil

    base = tmp_path / "base"
    shutil.copytree(data_guard.DATA_DIR, base)
    new = tmp_path / "new"
    shutil.copytree(data_guard.DATA_DIR, new)
    out = tmp_path / "gh_output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    # Unchanged real data: nothing to hold.
    assert (
        data_guard.main(["--base-dir", str(base), "--data-dir", str(new), "--github-output"]) == 0
    )
    assert out.read_text() == "hold=false\n"
    # A model removed from the real data: held, and --strict fails.
    doc = json.loads((new / "anthropic.json").read_text())
    doc["models"].pop()
    (new / "anthropic.json").write_text(json.dumps(doc))
    args = ["--base-dir", str(base), "--data-dir", str(new), "--github-output", "--strict"]
    assert data_guard.main(args) == 1
    assert out.read_text().endswith("hold=true\n")


# ------------------------------------------------------------------ crosscheck


def test_crosscheck_reports_missing_and_differing_dates():
    registry = crosscheck.load_registry()
    feed = [
        {"provider": "OpenAI", "model_id": "gpt-made-up-0001", "shutdown_date": "2024-01-04"},
        {
            "provider": "Anthropic",
            "model_id": "claude-3-haiku-20240307",
            "shutdown_date": "2026-04-20",
        },
        {
            "provider": "Anthropic",
            "model_id": "claude-3-opus-20240229",
            "shutdown_date": "2026-02-05",
        },
        {"provider": "Google Vertex", "model_id": "claude-3-haiku", "shutdown_date": "2026-08-23"},
        {"provider": "Google Vertex", "model_id": "Claude Sonnet 4.5 on Google Cloud"},
        {"provider": "NewCo", "model_id": "newco-1", "shutdown_date": "2027-01-01"},
    ]
    report = crosscheck.crosscheck(feed, registry)
    assert [m for _, m, _, _ in report.missing] == ["gpt-made-up-0001"]
    assert [(p, m, ours, theirs) for p, m, ours, theirs, _ in report.differs] == [
        ("anthropic", "claude-3-opus-20240229", "2026-01-05", "2026-02-05")
    ]
    assert report.compared == 4
    assert report.skipped == {"NewCo": 1}
    assert report.unreadable == [("Google Vertex", "Claude Sonnet 4.5 on Google Cloud")]
    text = report.markdown()
    assert "Date differs" in text and "Possibly missing: 1" in text


def test_crosscheck_never_breaks_the_sync(tmp_path):
    bad = tmp_path / "feed.json"
    bad.write_text("not json")
    out = tmp_path / "r.md"
    args = ["--input", str(bad), "--report", str(out), "--only", "deprecations.info"]
    args += ["--seen", str(tmp_path / "seen.json")]
    assert crosscheck.main(args) == 0
    assert "Skipped" in out.read_text()


def test_crosscheck_reads_litellm_and_models_dev(tmp_path):
    litellm = {
        "sample_spec": {"deprecation_date": "date"},  # LiteLLM's schema example: not a model
        "bedrock/converse/us-east-1/anthropic.claude-3-haiku-20240307-v1:0": {
            "litellm_provider": "bedrock_converse",
            "deprecation_date": "2099-01-01",
            "deprecation_source": "https://docs.aws.amazon.com/x",
        },
        "openai/gpt-made-up-0002": {"litellm_provider": "openai", "deprecation_date": "2027-01-01"},
        "gpt-4o": {"litellm_provider": "openai"},  # no date: not compared
        "databricks/dbrx": {"litellm_provider": "databricks", "deprecation_date": "2027-01-01"},
        "bedrock/1-month-commitment/x": {
            "litellm_provider": "bedrock",
            "deprecation_date": "2027-01-01",
        },
    }
    feed = crosscheck.from_litellm(litellm)
    report = crosscheck.crosscheck(feed, crosscheck.load_registry(), "LiteLLM")
    assert [m for _, m, _, _, _ in report.differs] == ["anthropic.claude-3-haiku-20240307-v1:0"]
    assert [m for _, m, _, _ in report.missing] == ["gpt-made-up-0002"]
    assert report.skipped == {"databricks": 1}  # sample_spec is not a model
    assert "| LiteLLM |" in report.markdown()

    modelsdev = {
        "openai": {
            "models": {"gpt-made-up-0003": {"id": "gpt-made-up-0003", "status": "deprecated"}}
        },
        "poe": {"models": {"x-1": {"status": "deprecated"}}},
        "anthropic": {"models": {"claude-opus-5-5": {"status": None}}},
    }
    report = crosscheck.crosscheck(
        crosscheck.from_modelsdev(modelsdev), crosscheck.load_registry(), "models.dev"
    )
    assert [m for _, m, _, _ in report.missing] == ["gpt-made-up-0003"]
    assert report.skipped == {"poe": 1} and not report.differs

    # Each source fails on its own: a broken LiteLLM file doesn't hide models.dev.
    (tmp_path / "l.json").write_text("[]")
    (tmp_path / "m.json").write_text(json.dumps(modelsdev))
    out = tmp_path / "r.md"
    args = [
        "--litellm-input",
        str(tmp_path / "l.json"),
        "--modelsdev-input",
        str(tmp_path / "m.json"),
    ]
    assert (
        crosscheck.main(
            [*args, "--only", "LiteLLM", "--only", "models.dev", "--report", str(out), "--no-save"]
        )
        == 0
    )
    text = out.read_text()
    assert "## Cross-check with LiteLLM\n\nSkipped" in text and "Possibly missing: 1" in text


def test_guard_holds_a_sharp_drop_in_an_active_list():
    old = {
        "openrouter.json": {
            "provider": "openrouter",
            "active": [f"a/m{i}" for i in range(50)],
            "models": [],
        }
    }
    small = {
        "openrouter.json": {
            "provider": "openrouter",
            "active": [f"a/m{i}" for i in range(48)],
            "models": [],
        }
    }
    big = {
        "openrouter.json": {
            "provider": "openrouter",
            "active": [f"a/m{i}" for i in range(30)],
            "models": [],
        }
    }
    assert not data_guard.compare(old, small).hold  # a few models leaving is normal
    f = data_guard.compare(old, big)
    assert f.active_dropped == [("openrouter", 50, 30)] and "dropped sharply" in f.markdown()


# ------------------------------------------------------------------ OpenRouter model list

sync_openrouter = _load("sync_openrouter")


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


def test_crosscheck_calls_out_providers_seen_for_the_first_time(tmp_path):
    seen = tmp_path / "seen.json"

    def run(providers):
        feed = [{"provider": p, "model_id": f"{p.lower()}-model-1"} for p in providers]
        (tmp_path / "feed.json").write_text(json.dumps(feed))
        out = tmp_path / "r.md"
        args = ["--input", str(tmp_path / "feed.json"), "--only", "deprecations.info"]
        crosscheck.main([*args, "--seen", str(seen), "--report", str(out)])
        return out.read_text()

    assert "New providers" not in run(["NewCo"])  # first run only records the list
    assert "New providers" not in run(["NewCo"])
    text = run(["NewCo", "OtherCo", "OpenAI"])  # OpenAI is tracked: never "new"
    assert "## New providers" in text and "`OtherCo` (1)" in text and "`NewCo`" not in text
    assert json.loads(seen.read_text()) == {"deprecations.info": ["NewCo", "OtherCo"]}


def test_crosscheck_survives_a_seen_file_that_is_not_an_object(tmp_path):
    seen = tmp_path / "seen.json"
    seen.write_text("[]")  # valid JSON, wrong shape
    (tmp_path / "feed.json").write_text(json.dumps([{"provider": "NewCo", "model_id": "n-1"}]))
    args = ["--input", str(tmp_path / "feed.json"), "--only", "deprecations.info"]
    assert crosscheck.main([*args, "--seen", str(seen), "--report", str(tmp_path / "r.md")]) == 0
    assert json.loads(seen.read_text()) == {"deprecations.info": ["NewCo"]}
