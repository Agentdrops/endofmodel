"""The sync PR's summary and the findings left for a person (scripts.checks.review)."""

import json

from scripts.checks import review

GPT4O = {
    "check": "OpenRouter disagrees with a hand-curated file",
    "provider": "openai",
    "model": "openai/gpt-4o-2024-05-13",
    "ours": "2026-10-23",
    "theirs": "2027-01-13",
    "url": "https://openrouter.ai/openai/gpt-4o-2024-05-13",
}
WHISPER = {
    "check": "LiteLLM has a different date",
    "provider": "azure",
    "model": "whisper",
    "ours": "2027-02-26",
    "theirs": "2026-12-15",
    "url": "https://litellm.example/models.json",
}
CHANGE = {
    "source": "official page",
    "provider": "azure",
    "model": "gpt-4.1",
    "field": "retires_on",
    "old": "2027-01-01",
    "new": "2027-03-01",
    "url": "https://learn.microsoft.com/retirements",
}


def _write(path, items, checked=None, changes=None):
    doc = {"items": items}
    if checked is not None:
        doc["checked"] = checked
    if changes is not None:
        doc["changes"] = changes
    path.write_text(json.dumps(doc), encoding="utf-8")
    return path


def test_first_run_flags_everything_and_remembers_it(tmp_path):
    state = tmp_path / "needs-review.json"
    items, _, _ = review.load([_write(tmp_path / "a.json", [GPT4O, WHISPER])])
    assert review.update(items, state) == [WHISPER, GPT4O]  # sorted by check
    assert json.loads(state.read_text())["items"] == [WHISPER, GPT4O]


def test_seen_findings_are_not_new_again(tmp_path):
    state = _write(tmp_path / "needs-review.json", [GPT4O, WHISPER])
    assert review.update([GPT4O, WHISPER], state) == []


def test_a_new_link_alone_is_not_a_new_finding(tmp_path):
    state = _write(tmp_path / "needs-review.json", [GPT4O])
    assert review.update([{**GPT4O, "url": "https://elsewhere"}], state) == []


def test_a_changed_date_is_new(tmp_path):
    state = _write(tmp_path / "needs-review.json", [GPT4O])
    moved = {**GPT4O, "theirs": "2027-02-01"}
    assert review.update([moved], state) == [moved]


def test_a_resolved_finding_is_dropped_without_review(tmp_path):
    state = _write(tmp_path / "needs-review.json", [GPT4O, WHISPER])
    assert review.update([GPT4O], state) == []
    assert json.loads(state.read_text())["items"] == [GPT4O]


def test_missing_and_broken_inputs_add_nothing(tmp_path):
    bad = tmp_path / "bad.json"
    bad.write_text("not json", encoding="utf-8")
    good = _write(tmp_path / "good.json", [GPT4O, GPT4O], changes=[CHANGE])
    assert review.load([tmp_path / "nope.json", bad, good]) == ([GPT4O], [CHANGE], set())


def test_a_check_that_could_not_run_keeps_its_findings(tmp_path):
    state = _write(tmp_path / "needs-review.json", [GPT4O, WHISPER])
    # Only OpenRouter ran today (LiteLLM failed to download), and it found nothing.
    assert review.update([], state, {GPT4O["check"]}) == []
    assert json.loads(state.read_text())["items"] == [WHISPER]


def test_our_source_link_comes_from_the_data(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    doc = {
        "provider": "openai",
        "source_url": "https://platform.openai.com/docs/deprecations",
        "models": [{"ids": ["gpt-4o-2024-05-13"], "notice_url": "https://openai.example/n"}],
    }
    (data / "openai.json").write_text(json.dumps(doc))
    sources = review.Sources(data)
    assert sources.url("openai", "openai/gpt-4o-2024-05-13") == "https://openai.example/n"
    assert sources.url("openai", "gpt-9") == "https://platform.openai.com/docs/deprecations"
    assert sources.url("nobody", "x") is None


def test_summary_lists_changes_and_findings_with_links(tmp_path):
    text = review.markdown([GPT4O], [CHANGE], 3, review.Sources(tmp_path))
    assert "1 change to the data" in text and "1 new finding" in text
    assert "3 findings you already saw" in text
    assert "| azure | `gpt-4.1` | retires_on | 2027-01-01 | **2027-03-01** |" in text
    assert "[official page](https://learn.microsoft.com/retirements)" in text
    assert "[2027-01-13](https://openrouter.ai/openai/gpt-4o-2024-05-13)" in text


def test_api_templates_are_not_linked():
    assert review._link("x", "https://management.azure.com/subscriptions/{id}/models") == "x"
    assert review._link("x", None) == "x"
    assert review._link("x", "https://a.example/p") == "[x](https://a.example/p)"


def test_changes_alone_merge_themselves(tmp_path):
    text = review.markdown([], [CHANGE], 0, review.Sources(tmp_path))
    assert "merges itself" in text and "Needs your review" not in text
    assert review.markdown([], [], 5, review.Sources(tmp_path)) == ""


def test_main_writes_report_and_output(tmp_path, monkeypatch):
    out = tmp_path / "gh-output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    src = _write(tmp_path / "a.json", [GPT4O], [GPT4O["check"]])
    state, report = tmp_path / "state.json", tmp_path / "review.md"
    args = [str(src), "--state", str(state), "--report", str(report), "--github-output"]
    args += ["--data-dir", str(tmp_path)]
    review.main(args)
    assert "review=true" in out.read_text()
    assert "Needs your review" in report.read_text()
    review.main(args)  # same findings again: nothing new
    assert out.read_text().splitlines()[-1] == "review=false"
    assert report.read_text() == ""


def test_every_source_writes_review_rows():
    from scripts.checks.crosscheck import Report as CrossReport
    from scripts.sources import watch
    from scripts.sync import pages
    from scripts.sync.openrouter import Report as ORReport

    r = ORReport()
    r.curated.append(("openai", "openai/gpt-4o-2024-05-13", "2027-01-13", "2026-10-23"))
    r.unscheduled.append(("zai", "glm-4.7", "2026-12-31"))
    r.changed.append(("mistral", "mistral-x", "2027-01-01", "2027-02-01"))
    assert r.review_items()[0] == GPT4O
    assert r.review_items()[1]["check"] == "OpenRouter dropped the expiry date"
    assert r.change_items()[0]["new"] == "2027-02-01"

    c = CrossReport(source="LiteLLM")
    c.differs.append(("azure", "whisper", "2027-02-26", "2026-12-15", WHISPER["url"]))
    assert c.review_items() == [WHISPER]

    p = pages.PageReport("azure", CHANGE["url"])
    p.updated.append(("gpt-4.1", "retires_on", "2027-01-01", "2027-03-01"))
    p.conflicts.append(("gpt-4o", ["2027-01-01", "2027-02-01"]))
    doc = pages.review_doc([p])
    assert doc["changes"] == [CHANGE]
    assert doc["items"][0]["theirs"] == "2027-01-01, 2027-02-01"
    assert doc["checked"] == [pages.CONFLICT_CHECK]

    w = watch.PageResult("xai", "https://docs.x.ai/models", new_dates=["2027-05-01", "2027-06-01"])
    w.date_models = {"2027-05-01": ["grok-9"]}  # 2027-06-01 has no model: not a finding
    w.unknown = {"grok-9"}
    doc = watch.review_doc([w])
    assert [i["check"] for i in doc["items"]] == [watch.UNKNOWN_CHECK, watch.NEW_DATE_CHECK]
    assert all(i["url"] == "https://docs.x.ai/models" and i["model"] for i in doc["items"])
    failed = watch.PageResult("xai", "https://docs.x.ai/models", error="timeout")
    assert watch.review_doc([failed])["checked"] == []  # keeps earlier findings


def test_a_refused_openrouter_response_keeps_its_findings(tmp_path, monkeypatch):
    from scripts.sync import openrouter

    report = openrouter.Report(catalog_blocked="40% of the list vanished")
    monkeypatch.setattr(openrouter, "fetch_models", lambda: [])
    monkeypatch.setattr(openrouter, "sync", lambda *a, **k: report)
    out = tmp_path / "or.json"
    openrouter.main(["--dry-run", "--review-out", str(out)])
    assert json.loads(out.read_text())["checked"] == []


def test_openrouter_rows_link_to_the_openrouter_page():
    from scripts.sync.openrouter import Report

    r = Report()
    r.openrouter_ids[("zai", "glm-4.7")] = "z-ai/glm-4.7"
    r.unscheduled.append(("zai", "glm-4.7", "2026-12-31"))
    r.unlisted.append(("openrouter", "mistralai/x", "2027-01-01"))
    r.changed.append(("zai", "glm-4.7", "2026-12-31", "2027-01-31"))
    urls = [i["url"] for i in r.review_items()]
    assert urls == ["https://openrouter.ai/z-ai/glm-4.7", "https://openrouter.ai/mistralai/x"]
    assert r.change_items()[0]["url"] == "https://openrouter.ai/z-ai/glm-4.7"


def test_page_conflicts_show_our_date_and_additions_every_field():
    from scripts.sync import pages

    p = pages.PageReport("azure", "https://learn.example/retire")
    p.conflicts.append(("gpt-4o", ["2027-01-01", "2027-02-01"]))
    p.ours["gpt-4o"] = "2026-12-01"
    p.added.append(("gpt-5", "2027-06-01"))
    p.new_entries["gpt-5"] = {"deprecated_on": "2027-01-01", "replacement": "gpt-6"}
    doc = pages.review_doc([p])
    assert doc["items"][0]["ours"] == "2026-12-01"
    assert [(c["field"], c["new"]) for c in doc["changes"]] == [
        ("retires_on", "2027-06-01"),
        ("deprecated_on", "2027-01-01"),
        ("replacement", "gpt-6"),
    ]


def test_watch_findings_are_scoped_to_their_page(tmp_path):
    from scripts.sources import watch

    a, b = "https://a.example/deprecations", "https://b.example/changelog"
    near = {"2027-05-01": ["grok-9"]}
    ok = watch.PageResult("xai", a, new_dates=["2027-05-01"], date_models=near)
    other = watch.PageResult("xai", b, new_dates=["2027-05-01"], date_models=near)
    first = watch.review_doc([ok, other])
    items, _, checked = review.load_from_docs([first])
    assert len(items) == 2  # the same date on two pages is two findings
    state = tmp_path / "state.json"
    review.update(items, state, checked)
    # Next run: page b fails, page a no longer shows the date.
    second = watch.review_doc([watch.PageResult("xai", a), watch.PageResult("xai", b, error="x")])
    items, _, checked = review.load_from_docs([second])
    review.update(items, state, checked)
    kept = json.loads(state.read_text())["items"]
    assert [i["scope"] for i in kept] == [b]  # a's resolved finding dropped, b's kept


def test_a_finding_without_a_model_is_never_reported(tmp_path):
    # Whichever step writes it: no row with an empty model reaches the PR or the state file.
    named = {
        "check": "c",
        "provider": "xai",
        "model": "grok-9",
        "ours": None,
        "theirs": "2027-05-01",
    }
    docs = [
        {
            "items": [
                named,
                {**named, "model": ""},
                {**named, "model": None},
                {**named, "model": " "},
            ]
        }
    ]
    items, _, checked = review.load_from_docs(docs)
    assert [i["model"] for i in items] == ["grok-9"]
    state = tmp_path / "state.json"
    review.update(items, state, checked)
    assert all(i["model"] for i in json.loads(state.read_text())["items"])
    text = review.markdown(items, [], 0, review.Sources())
    assert "| `grok-9` |" in text and "(see page)" not in text and "| `` |" not in text


def test_a_stored_finding_without_a_model_is_not_kept(tmp_path):
    # The page watch used to store removed dates with no model. When its check can't run
    # (the page failed to load), stored findings are kept: but not one without a model.
    stored = {"check": "c", "provider": "xai", "ours": None, "theirs": "2027-05-01", "scope": "u"}
    state = tmp_path / "state.json"
    old = [{**stored, "model": ""}, {**stored, "model": None}, {**stored, "model": "grok-9"}]
    state.write_text(json.dumps({"items": old}))
    assert review.update([], state, checked=set()) == []  # "c @ u" didn't run
    assert [i["model"] for i in json.loads(state.read_text())["items"]] == ["grok-9"]
