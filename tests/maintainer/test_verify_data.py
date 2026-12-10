import json

from scripts.checks import verify as v

PAGE = """# Deprecations

| Shutdown date | Model | Replacement |
| --- | --- | --- |
| 2026-03-01 | `old-model-1` | `new-model-2` |
| 2026-09-01 | `other-model-1` | `new-model-2` |

### 2025-06-01: Legacy models

On May 1, 2025 we announced that `legacy-a` and `legacy-b` retire on June 1, 2025.
"""


def _write(tmp_path, models, source="https://example.com/deprecations"):
    # Its own folder: the shared fixtures write other data files into tmp_path.
    tmp_path = tmp_path / "data"
    tmp_path.mkdir(exist_ok=True)
    doc = {
        "provider": "testco",
        "snapshot_date": "2026-01-01",
        "source_url": source,
        "models": models,
    }
    (tmp_path / "testco.json").write_text(json.dumps(doc), encoding="utf-8")


def _entry(ids, retires, deprecated=None):
    return {"ids": ids, "retires_on": retires, "deprecated_on": deprecated, "replacement": None}


def _run(tmp_path, monkeypatch, models):
    _write(tmp_path, models)
    v._cache.clear()
    monkeypatch.setattr(v, "fetch_page", lambda url, markdown=True: PAGE)
    return {r.ids[0]: r for r in v.verify(tmp_path / "data")}


def test_date_in_the_same_row_is_ok(tmp_path, monkeypatch):
    res = _run(tmp_path, monkeypatch, [_entry(["old-model-1"], "2026-03-01")])
    assert res["old-model-1"].status == "ok"


def test_date_from_another_row_is_flagged(tmp_path, monkeypatch):
    # 2026-09-01 is on the page, but in other-model-1's row, not old-model-1's.
    res = _run(tmp_path, monkeypatch, [_entry(["old-model-1"], "2026-09-01")])
    assert res["old-model-1"].status == "date"


def test_missing_id_is_flagged(tmp_path, monkeypatch):
    res = _run(tmp_path, monkeypatch, [_entry(["ghost-model-9"], "2026-03-01")])
    assert res["ghost-model-9"].status == "id"


def test_id_is_matched_whole(tmp_path, monkeypatch):
    # "old-model" is a prefix of "old-model-1": it must not count as on the page.
    res = _run(tmp_path, monkeypatch, [_entry(["old-model"], "2026-03-01")])
    assert res["old-model"].status == "id"


def test_dated_notice_section_checks_both_dates(tmp_path, monkeypatch):
    res = _run(
        tmp_path,
        monkeypatch,
        [
            _entry(["legacy-a"], "2025-06-01", "2025-05-01"),
            _entry(["legacy-b"], "2025-06-01", "2025-04-01"),
        ],
    )
    assert res["legacy-a"].status == "ok"
    assert res["legacy-b"].status == "date"  # deprecation date not on the page


def test_no_date_entry_only_needs_the_id(tmp_path, monkeypatch):
    res = _run(tmp_path, monkeypatch, [_entry(["other-model-1"], None)])
    assert res["other-model-1"].status == "no-date"


def test_page_that_fails_is_reported(tmp_path, monkeypatch):
    _write(tmp_path, [_entry(["old-model-1"], "2026-03-01")])
    v._cache.clear()

    def boom(url):
        raise OSError("down")

    monkeypatch.setattr(v, "fetch_page", boom)
    assert v.verify(tmp_path / "data")[0].status == "page"


def test_openrouter_entries_use_expiration_date(tmp_path):
    doc = {
        "provider": "openrouter",
        "snapshot_date": "2026-01-01",
        "source_url": "https://openrouter.ai/models",
        "models": [_entry(["a/kept"], "2099-01-01"), _entry(["a/moved"], "2099-01-01")],
    }
    listed = [
        {"id": "a/kept", "expiration_date": "2099-01-01"},
        {"id": "a/moved", "expiration_date": "2099-06-01"},
    ]
    res = {r.ids[0]: r for r in v.verify_openrouter("openrouter", doc["models"], listed)}
    assert res["a/kept"].status == "ok"
    assert res["a/moved"].status == "date"


def test_entries_citing_their_own_page_are_checked_there(tmp_path, monkeypatch):
    # An OpenRouter-synced file with a hand-added entry citing the provider's own page:
    # that entry is checked against its page, not waved through as gone from OpenRouter.
    data = tmp_path / "data"
    data.mkdir()
    doc = {
        "provider": "testco",
        "snapshot_date": "2026-01-01",
        "source_url": "https://openrouter.ai/models",
        "models": [
            _entry(["testco/on-or"], "2099-01-01"),
            {**_entry(["old-model-1"], "2026-03-01"), "notice_url": "https://example.com/d"},
            {**_entry(["ghost-model-9"], "2020-01-01"), "notice_url": "https://example.com/d"},
        ],
    }
    (data / "testco.json").write_text(json.dumps(doc), encoding="utf-8")
    v._cache.clear()
    monkeypatch.setattr(v, "fetch_page", lambda url, markdown=True: PAGE)
    monkeypatch.setattr(
        v,
        "_get",
        lambda url: (
            json.dumps({"data": [{"id": "testco/on-or", "expiration_date": "2099-01-01"}]}),
            "",
        ),
    )
    res = {r.ids[0]: r for r in v.verify(data)}
    assert (res["testco/on-or"].status, res["testco/on-or"].url) == ("ok", v.OPENROUTER_API)
    assert (res["old-model-1"].status, res["old-model-1"].url) == ("ok", "https://example.com/d")
    # Past its date and not on OpenRouter: before, that passed as "ok". Now it's checked.
    assert res["ghost-model-9"].status == "id"


def test_date_inside_a_model_id_is_not_a_lifecycle_date(tmp_path, monkeypatch):
    page = (
        "| Model | Status | Replacement |\n| --- | --- | --- |\n"
        "| `snap-2024-05-13` | Retired | `x` |\n"
    )
    _write(tmp_path, [_entry(["snap-2024-05-13"], "2024-05-13")])
    v._cache.clear()
    monkeypatch.setattr(v, "fetch_page", lambda url, markdown=True: page)
    assert v.verify(tmp_path / "data")[0].status == "date"


def test_own_row_without_a_date_blocks_its_section(tmp_path, monkeypatch):
    # The ID's row has no readable date; 2026-03-01 in the same section is other-a's.
    page = (
        "## Retirements\n\n| Model | Shutdown | Replacement |\n| --- | --- | --- |\n"
        "| `other-a` | 2026-03-01 | `n` |\n| `quiet-b` | TBD | `n` |\n"
    )
    _write(tmp_path, [_entry(["quiet-b"], "2026-03-01")])
    v._cache.clear()
    monkeypatch.setattr(v, "fetch_page", lambda url, markdown=True: page)
    assert v.verify(tmp_path / "data")[0].status == "date"


def test_key_value_card_rows_still_find_the_date(tmp_path, monkeypatch):
    # Vertex model cards: the ID and the date sit on different two-cell rows of one card.
    page = "## Card\n\n| Model ID | `card-m` ||\n| Shutdown date | June 1, 2026 ||\n"
    _write(tmp_path, [_entry(["card-m"], "2026-06-01")])
    v._cache.clear()
    monkeypatch.setattr(v, "fetch_page", lambda url, markdown=True: page)
    assert v.verify(tmp_path / "data")[0].status == "ok"


def test_openrouter_fetch_failure_is_reported_not_raised(tmp_path, monkeypatch):
    _write(tmp_path, [_entry(["a/m"], "2099-01-01")], source="https://openrouter.ai/models")
    v._cache.clear()

    def boom(url):
        raise OSError("down")

    monkeypatch.setattr(v, "_get", boom)
    res = v.verify(tmp_path / "data")
    assert [r.status for r in res] == ["page"]


def test_markdown_lists_problems(tmp_path, monkeypatch):
    res = _run(tmp_path, monkeypatch, [_entry(["ghost-model-9"], "2026-03-01")])
    text = v.markdown(list(res.values()))
    assert "ID not on the cited page (1)" in text and "ghost-model-9" in text


def test_a_release_date_on_the_model_card_does_not_veto_its_section(tmp_path, monkeypatch):
    # Vertex partner pages: a section's prose holds the lifecycle dates, its card the
    # release date. The card names the ID with a date that isn't ours, but a release date
    # says nothing about retirement, so the section still confirms the entry.
    page = (
        "## Jamba 1.5 Large\n\n"
        "Jamba 1.5 Large is **deprecated as of August 27, 2025** and will be "
        "**shut down on February 27, 2026**.\n\n"
        "| Model ID | `jamba-1.5-large` ||\n"
        "| Versions | - `jamba-1.5-large` - **Release date:** August 22, 2024 ||\n"
    )
    v._cache.clear()
    monkeypatch.setattr(v, "fetch_page", lambda url, markdown=True: page)
    _write(tmp_path, [_entry(["jamba-1.5-large"], "2026-02-27", "2025-08-27")])
    (res,) = v.verify(tmp_path / "data")
    assert res.status == "ok"


def test_an_entry_the_markdown_copy_misses_is_checked_on_the_html(tmp_path, monkeypatch):
    # Google Cloud's Markdown copies lag their HTML: a date moved on the live page is
    # confirmed there, and a date on neither copy still fails.
    stale = "| Model | Shutdown date |\n| --- | --- |\n| `m-1` | November 30, 2026 |\n"
    live = "<table><tr><td><code>m-1</code></td><td>December 8, 2026</td></tr></table>"
    v._cache.clear()
    monkeypatch.setattr(v, "fetch_page", lambda url, markdown=True: stale if markdown else live)
    _write(tmp_path, [_entry(["m-1"], "2026-12-08"), _entry(["m-1"], "2026-01-01")])
    moved, wrong = v.verify(tmp_path / "data")
    assert moved.status == "ok" and moved.detail.startswith("HTML page")
    assert wrong.status == "date"


def test_a_launched_on_date_is_a_release_date():
    assert v._lifecycle_dates("`m-1` was launched on August 22, 2024") == set()
    assert v._lifecycle_dates("`m-1` was released on 2024-08-22") == set()
    assert v._lifecycle_dates("`m-1` retires on June 30, 2025") == {v.date(2025, 6, 30)}


def test_a_model_named_only_in_the_site_navigation_is_not_on_the_page(tmp_path, monkeypatch):
    # The sidebar names m-1; the page's only date belongs to another model. Without
    # dropping <nav>, the whole-page block would pair the two and confirm m-1.
    html = (
        "<html><body><nav><ul><li><a>m-1</a></li></ul></nav>"
        "<p><code>other-1</code> retires on March 1, 2027.</p></body></html>"
    )
    v._cache.clear()
    monkeypatch.setattr(v, "fetch_page", lambda url, markdown=True: html)
    _write(tmp_path, [_entry(["m-1"], "2027-03-01")])
    (res,) = v.verify(tmp_path / "data")
    assert res.status == "id"


def test_the_html_recheck_keeps_an_entry_without_dates_found_there(tmp_path, monkeypatch):
    stale = "| Model | Shutdown date |\n| --- | --- |\n| `other-1` | March 1, 2027 |\n"
    live = "<table><tr><td><code>m-1</code></td><td>Deprecated</td><td>x</td></tr></table>"
    v._cache.clear()
    monkeypatch.setattr(v, "fetch_page", lambda url, markdown=True: stale if markdown else live)
    _write(tmp_path, [_entry(["m-1"], None)])
    (res,) = v.verify(tmp_path / "data")
    assert res.status == "no-date" and res.detail.startswith("HTML page")


def test_ordinal_dates_and_a_comma_after_the_month_are_read():
    assert v._dates("deprecated on February, 28th, 2026") == {v.date(2026, 2, 28)}
    assert v._dates("retires 1st March 2027") == {v.date(2027, 3, 1)}


def test_a_date_without_a_year_takes_the_year_of_its_dated_heading():
    # Gemini's changelog: "## November 4, 2025 ... shut down: * December 9th: - model".
    assert v._dates("November 4, 2025 shutdown schedule: * December 9th: - x") == {
        v.date(2025, 11, 4),
        v.date(2025, 12, 9),
    }
    # Perplexity's: "**April 2024** ... as of May 14".
    assert v.date(2024, 5, 14) in v._dates("**April 2024** as of May 14, models retire")
    # A heading late in the year: January is the next year's.
    assert v.date(2026, 1, 5) in v._dates("December 1, 2025: shut down on January 5")
    # No dated heading: no guess.
    assert v._dates("shut down on May 14") == set()


def test_only_an_opening_heading_date_dates_a_yearless_one():
    # A release date in a sentence anchors nothing: May 14 has no year to take.
    assert v._dates("model-1 launched on January 1, 2025 and shuts down on May 14") == {
        v.date(2025, 1, 1)
    }
    assert v.date(2026, 10, 2) in v._dates("## Date: 2026-09-10 retired on October 2")


def test_a_yearless_february_29_takes_the_next_leap_year():
    assert v.date(2028, 2, 29) in v._dates("## November 1, 2027 shut down on February 29")
