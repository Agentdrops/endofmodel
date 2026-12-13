"""Findings the daily sync leaves for a person (scripts.checks.review)."""

import json

from scripts.checks import review

GPT4O = {
    "check": "OpenRouter disagrees with a hand-curated file",
    "provider": "openai",
    "model": "openai/gpt-4o-2024-05-13",
    "ours": "2026-10-23",
    "theirs": "2027-01-13",
}
WHISPER = {
    "check": "LiteLLM has a different date",
    "provider": "azure",
    "model": "whisper",
    "ours": "2027-02-26",
    "theirs": "2026-12-15",
}


def _write(path, items, checked=None):
    doc = {"items": items} if checked is None else {"checked": checked, "items": items}
    path.write_text(json.dumps(doc), encoding="utf-8")
    return path


def test_first_run_flags_everything_and_remembers_it(tmp_path):
    state = tmp_path / "needs-review.json"
    items, _ = review.load_items([_write(tmp_path / "a.json", [GPT4O, WHISPER])])
    assert review.update(items, state) == [WHISPER, GPT4O]  # sorted by check
    assert json.loads(state.read_text())["items"] == [WHISPER, GPT4O]


def test_seen_findings_are_not_new_again(tmp_path):
    state = _write(tmp_path / "needs-review.json", [GPT4O, WHISPER])
    assert review.update([GPT4O, WHISPER], state) == []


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
    good = _write(tmp_path / "good.json", [GPT4O, GPT4O])
    assert review.load_items([tmp_path / "nope.json", bad, good]) == ([GPT4O], set())


def test_a_check_that_could_not_run_keeps_its_findings(tmp_path):
    state = _write(tmp_path / "needs-review.json", [GPT4O, WHISPER])
    # Only OpenRouter ran today (LiteLLM failed to download), and it found nothing.
    assert review.update([], state, {GPT4O["check"]}) == []
    assert json.loads(state.read_text())["items"] == [WHISPER]


def test_main_writes_report_and_output(tmp_path, monkeypatch):
    out = tmp_path / "gh-output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    src = _write(tmp_path / "a.json", [GPT4O], [GPT4O["check"]])
    state, report = tmp_path / "state.json", tmp_path / "review.md"
    args = [str(src), "--state", str(state), "--report", str(report), "--github-output"]
    review.main(args)
    assert "review=true" in out.read_text()
    assert "Needs your review: 1 new finding" in report.read_text()
    review.main(args)  # same findings again: nothing new
    assert out.read_text().splitlines()[-1] == "review=false"
    assert report.read_text() == ""


def test_reports_expose_review_items():
    from scripts.checks.crosscheck import Report as CrossReport
    from scripts.sync.openrouter import Report as ORReport

    r = ORReport()
    r.curated.append(("openai", "openai/gpt-4o-2024-05-13", "2027-01-13", "2026-10-23"))
    r.unscheduled.append(("zai", "glm-4.7", "2026-12-31"))
    assert r.review_items()[0] == GPT4O
    assert r.review_items()[1]["check"] == "OpenRouter dropped the expiry date"

    c = CrossReport(source="LiteLLM")
    c.differs.append(("azure", "whisper", "2027-02-26", "2026-12-15", "https://x"))
    assert c.review_items() == [WHISPER]
