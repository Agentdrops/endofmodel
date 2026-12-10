"""Cross-checks against deprecations.info, LiteLLM and models.dev (scripts.checks.crosscheck)."""

import json
from datetime import date

from scripts.checks import crosscheck

TODAY = date(2026, 12, 10)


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
