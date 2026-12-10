"""Syncing retirement dates from official deprecation pages (no API keys)."""

import copy
import importlib.util
import json
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))


def _load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / f"scripts/{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


page_tables = _load("page_tables")
sync_pages = _load("sync_pages")

TODAY = date(2026, 12, 10)
URL = "https://example.test/deprecations"

OPENAI_PAGE = """
| Shutdown date | Affected model | Status | Recommended replacement | Notice date |
| --- | --- | --- | --- | --- |
| **Mar 3, 2027** | `gpt-made-up-1` | Deprecated | `gpt-made-up-2` | 2026-12-01 |
| **Jan 4, 2024** | `old-model-1`, `old-model-2` | Shut down | No one-to-one replacement | |
| **Oct 28, 2024** | New fine-tuning training on `old-model-1` | Shut down | | |
| **Sep 1, 2026** | `codex-x-1` | Shut down | | |
| **Mar 1, 2026** | `codex-x-1` | Shut down | | |
| **2026-05-01** | `codestral-latest` | Deprecated | | |
"""


def doc(models):
    return {
        "provider": "openai",
        "snapshot_date": "2026-01-01",
        "source_url": URL,
        "models": models,
    }


def entry(ids, retires, **kw):
    return {"ids": ids, "deprecated_on": None, "retires_on": retires, "replacement": None, **kw}


def test_dates_in_every_format_providers_use():
    text = "2026-04-14, Jan 4, 2024, September 21st, 2026, 3 March 2027 and 09/21/26"
    assert page_tables.parse_dates(text) == [
        date(2026, 4, 14),
        date(2024, 1, 4),
        date(2026, 9, 21),
        date(2027, 3, 3),
        date(2026, 9, 21),
    ]


def test_tables_in_markdown_html_markdoc_and_key_value_lists():
    html = (
        "<table><tr><th>Model</th><th>Version</th><th>Retirement date</th></tr>"
        "<tr><td>gpt-x</td><td>2025-04-14</td><td>2027-04-14 <sup>1</sup></td></tr></table>"
    )
    [r] = page_tables.records(html, join_version=True)
    assert r.ids == ["gpt-x-2025-04-14", "gpt-x"] and r.retires_on == date(2027, 4, 14)

    markdoc = """{% table %}
  * Model
  * Shutdown date
  ---
  * `gemini-x-1`
  * June 1, 2026
{% /table %}"""
    [r] = page_tables.records(markdoc)
    assert r.ids == ["gemini-x-1"] and r.retires_on == date(2026, 6, 1)

    aws = """
- **Anthropic**
  - **Model ID:** anthropic.claude-x-v1:0
  - **Regions:** us-east-1 / **Legacy date:** March 10, 2026 / **EOL date:** September 10, 2026
  - **Regions:** eu-west-1 / **Legacy date:** March 10, 2026 / **EOL date:** November 13, 2026
"""
    rows = page_tables.records(aws)
    assert {r.retires_on for r in rows} == {date(2026, 9, 10), date(2026, 11, 13)}
    assert rows[0].deprecated_on == date(2026, 3, 10)


def test_feature_rows_active_rows_and_training_tables_are_skipped():
    recs = page_tables.records(OPENAI_PAGE)
    assert [r.ids for r in recs][:2] == [["gpt-made-up-1"], ["old-model-1", "old-model-2"]]
    assert recs[0].replacement == "gpt-made-up-2" and recs[1].replacement is None
    active = "| API model name | Current state | Tentative retirement date |\n|---|---|---|\n"
    active += "| `claude-x-5` | Active | 2027-11-09 |\n| `claude-x-4` | Deprecated | 2027-01-09 |\n"
    assert [r.ids for r in page_tables.records(active)] == [["claude-x-4"]]
    training = "| Model | Training retirement date | Deployment retirement date |\n|---|---|---|\n"
    assert page_tables.records(training + "| `gpt-x` | 2026-01-01 | 2026-02-01 |\n") == []


TOGETHER_PAGE = """
## Deprecation history

### Inference

| Removal date | Model | Supported by on-demand dedicated endpoints |
| --- | --- | --- |
| 2026-07-29 | `org/served-model-1` | Yes |

### Fine-tuning

The models below can no longer be fine-tuned.

| Removal date | Model | Suggested replacement |
| --- | --- | --- |
| 2026-07-29 | `org/tunable-base-1` | `org/tunable-base-2` |

#### Older fine-tuning bases

| Removal date | Model | Suggested replacement |
| --- | --- | --- |
| 2025-01-01 | `org/tunable-base-0` | |

## Recommended actions

| Removal date | Model | Replacement |
| --- | --- | --- |
| 2026-08-01 | `org/served-model-2` | |
"""


def test_fine_tuning_sections_are_skipped():
    # Together's fine-tuning table has ordinary headers: only its heading says what it is.
    recs = page_tables.records(TOGETHER_PAGE)
    assert [r.ids for r in recs] == [["org/served-model-1"], ["org/served-model-2"]]
    html = (
        "<h2>Inference</h2><table><tr><th>Model</th><th>Removal date</th></tr>"
        "<tr><td>org/a-1</td><td>2026-01-01</td></tr></table>"
        "<h2>Fine-tuning</h2><table><tr><th>Model</th><th>Removal date</th></tr>"
        "<tr><td>org/b-1</td><td>2026-01-01</td></tr></table>"
    )
    assert [r.ids for r in page_tables.records(html)] == [["org/a-1"]]
    # A Markdown heading may be indented by up to three spaces.
    indented = TOGETHER_PAGE.replace("### Fine-tuning", "   ### Fine-tuning")
    assert [r.ids for r in page_tables.records(indented)] == [
        ["org/served-model-1"],
        ["org/served-model-2"],
    ]


def test_sync_adds_new_models_updates_dates_and_never_deletes():
    data = doc(
        [
            entry(["old-model-1", "old-model-2"], "2024-01-04", notes="keep me"),
            entry(["codex-x-1"], "2026-09-01"),
            entry(["gpt-only-ours"], "2025-01-01"),
        ]
    )
    rep = sync_pages.sync_page(URL, "openai", {}, OPENAI_PAGE, data, TODAY)
    assert rep.added == [("gpt-made-up-1", "2027-03-03")]
    new = data["models"][-1]
    assert new == {
        "ids": ["gpt-made-up-1"],
        "deprecated_on": "2026-12-01",
        "retires_on": "2027-03-03",
        "replacement": "gpt-made-up-2",
        "notice_url": URL,
    }
    assert data["models"][0]["notes"] == "keep me"  # hand-written fields stay
    assert len(data["models"]) == 4  # nothing deleted, -latest alias not added
    # Listed twice with two dates, ours is one of them: left alone, not a conflict.
    assert data["models"][1]["retires_on"] == "2026-09-01" and rep.conflicts == []

    data["models"][1]["retires_on"] = "2026-08-01"
    rep = sync_pages.sync_page(URL, "openai", {}, OPENAI_PAGE, data, TODAY)
    assert rep.conflicts == [("codex-x-1", ["2026-03-01", "2026-09-01"])]
    assert data["models"][1]["retires_on"] == "2026-08-01"


def test_a_page_that_disagrees_with_most_of_our_data_writes_nothing():
    rows = "".join(f"| 2027-01-0{i} | `m-{i}` |\n" for i in range(1, 7))
    page = "| Shutdown date | Model |\n|---|---|\n" + rows + "| 2027-02-01 | `m-new` |\n"
    data = doc([entry([f"m-{i}"], "2026-01-01") for i in range(1, 7)])
    before = copy.deepcopy(data)
    rep = sync_pages.sync_page(URL, "openai", {}, page, data, TODAY)
    assert rep.held and data == before
    assert "HOLD" in sync_pages.markdown([rep])

    # One changed date out of six is a real update, not a broken page.
    data["models"][0]["retires_on"] = "2026-12-31"
    for i in range(2, 7):
        data["models"][i - 1]["retires_on"] = f"2027-01-0{i}"
    rep = sync_pages.sync_page(URL, "openai", {}, page, data, TODAY)
    assert not rep.held
    assert rep.updated == [("m-1", "retires_on", "2026-12-31", "2027-01-01")]
    assert rep.added == [("m-new", "2027-02-01")]


def test_a_page_with_no_table_or_only_unfamiliar_models_is_held():
    data = doc([entry([f"m-{i}"], f"2027-01-0{i}") for i in range(1, 7)])
    before = copy.deepcopy(data)
    # The page loaded, but its table is gone: the provider would silently stop syncing.
    rep = sync_pages.sync_page(URL, "openai", {}, "Our models are listed elsewhere.", data, TODAY)
    assert rep.held and "no deprecation table" in rep.hold_reason
    # A changed layout yielding only IDs we don't know: too little overlap to trust.
    rows = "".join(f"| 2027-03-0{i} | `x-{i}` |\n" for i in range(1, 7))
    page = "| Shutdown date | Model |\n|---|---|\n" + rows
    rep = sync_pages.sync_page(URL, "openai", {}, page, data, TODAY)
    assert rep.held and rep.added == [] and data == before
    assert "shares only 0" in sync_pages.markdown([rep])
    # A few new models next to known ones are ordinary news.
    page += "".join(f"| 2027-01-0{i} | `m-{i}` |\n" for i in range(1, 7))
    rep = sync_pages.sync_page(URL, "openai", {}, page, data, TODAY)
    assert not rep.held and len(rep.added) == 6


def test_impossible_dates_are_skipped_and_backticked_words_are_ids():
    assert page_tables.parse_dates("February 30, 2027 or 30 February 2027, then 2027-03-01") == [
        date(2027, 3, 1)
    ]
    assert page_tables.model_ids_in("`command`, `summarize`") == ["command", "summarize"]
    assert page_tables.model_ids_in("None") == []  # a loose word still needs a digit or dash


def test_pages_listing_current_models_add_them_only_near_retirement():
    page = (
        "| Model ID | Release date | Retirement date |\n|---|---|---|\n"
        "| `gemini-far` | May 1, 2026 | 2027-10-13 |\n"
        "| `gemini-near` | May 1, 2025 | 2027-01-28 |\n"
    )
    data = doc([])
    rep = sync_pages.sync_page(URL, "vertex", {"lists_active": True}, page, data, TODAY)
    assert rep.added == [("gemini-near", "2027-01-28")]


def test_bedrock_uses_the_earliest_regional_date_and_real_model_ids():
    page = """
- **Anthropic**
  - **Model ID:** anthropic.claude-x-v1:0
  - **Regions:** us-east-1 / **EOL date:** November 13, 2026
- **Anthropic**
  - **Model ID:** anthropic.claude-x-v1:0
  - **Regions:** eu-west-1 / **EOL date:** September 10, 2026
- **Endpoints**
  - **Model ID:** bedrock-runtime
  - **EOL date:** March 30, 2027
"""
    data = doc([])
    rep = sync_pages.sync_page(URL, "bedrock", {"regional": True}, page, data, TODAY)
    assert rep.added == [("anthropic.claude-x-v1:0", "2026-09-10")]


def test_azure_needs_a_version_and_matches_our_bare_name():
    page = (
        "<table><tr><th>Model</th><th>Version</th><th>Retirement date</th></tr>"
        "<tr><td>tts-x</td><td>001</td><td>2027-01-20</td></tr>"
        "<tr><td>gpt-y, gpt-y-32k</td><td>0613</td><td>2027-01-20</td></tr>"
        "<tr><td>gpt-z</td><td></td><td>2027-01-20</td></tr></table>"
    )
    data = doc([entry(["tts-x"], "2026-12-15")])
    rep = sync_pages.sync_page(URL, "azure", {"join_version": True}, page, data, TODAY)
    assert rep.added == []  # several models in one cell, or no version: skipped
    assert rep.updated == [("tts-x-001", "retires_on", "2026-12-15", "2027-01-20")]


def test_sync_writes_files_and_never_breaks_on_a_failed_page(tmp_path):
    (tmp_path / "openai.json").write_text(json.dumps(doc([]), indent=2) + "\n")
    anth = doc([]) | {"provider": "anthropic", "active": ["claude-x-5"]}
    (tmp_path / "anthropic.json").write_text(json.dumps(anth, indent=2) + "\n")
    pages = {
        URL: ("openai", "", {}),
        URL + "/2": ("anthropic", "", {}),
        URL + "/down": ("anthropic", "", {}),
    }

    def get(url):
        if url.endswith("/down"):
            raise OSError("timed out")
        return OPENAI_PAGE.replace("gpt-made-up", "claude-x") if url.endswith("/2") else OPENAI_PAGE

    reports = sync_pages.sync(tmp_path, get=get, today=TODAY, pages=pages)
    assert reports[2].error == "timed out"
    openai = json.loads((tmp_path / "openai.json").read_text())
    assert openai["snapshot_date"] == "2026-12-10"
    assert openai["models"][0]["ids"] == ["gpt-made-up-1"]
    anthropic = json.loads((tmp_path / "anthropic.json").read_text())
    assert anthropic["models"][0]["ids"] == ["claude-x-1"]
    # Its date says how fresh the active list is: a deprecation entry doesn't change that.
    assert anthropic["snapshot_date"] == "2026-01-01"

    before = (tmp_path / "openai.json").read_text()
    sync_pages.sync(tmp_path, get=get, today=TODAY, pages=pages)
    assert (tmp_path / "openai.json").read_text() == before  # same page: no change


def test_every_write_page_is_also_watched():
    watched = {url for _, url, _ in _load("page_watch").PAGES}
    assert set(sync_pages.WRITE) <= watched
