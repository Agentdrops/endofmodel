"""The daily watch of official deprecation pages (no API keys)."""

import json

from scripts.common import ROOT
from scripts.sources import watch as page_watch

PAGES = [("openai", "https://example.test/deprecations", ".md")]
FILLER = "\n" + "Deprecations are announced on this page. " * 20

WEEK1 = (
    "| Shutdown | Model | Replacement |\n|---|---|---|\n"
    "| 2026-04-14 | gpt-4.5-preview | gpt-4.1 |\n"
    "See https://platform.example.com/docs/models-v2.html and run pip install foo-1.2" + FILLER
)
WEEK2 = WEEK1 + "\n| March 3, 2027 | gpt-made-up-0009 | gpt-4.1 |\n"


def run(state, text):
    return page_watch.check(PAGES, state, page_watch.known_ids(), get=lambda url: text)[0]


def test_ids_and_dates_are_read_from_markdown_and_html():
    ids = page_watch.model_ids(WEEK2)
    assert {"gpt-4.5-preview", "gpt-made-up-0009"} <= ids
    assert not any("example.com" in i or i.startswith("2026") for i in ids)
    assert page_watch.dates(WEEK2) == {"2026-04-14", "2027-03-03"}
    html = "<html><script>var x='gpt-hidden-1'</script><td>o3-mini-2025-01-31</td></html>"
    assert page_watch.model_ids(page_watch.page_text(html)) == {"o3-mini-2025-01-31"}


def test_first_run_records_then_reports_only_changes():
    state = {}
    first = run(state, WEEK1)
    assert first.first and not first.changed
    again = run(state, WEEK1)
    assert not again.changed and not again.first  # same page: nothing to report

    res = run(state, WEEK2)
    assert res.new_ids == ["gpt-made-up-0009"]
    assert res.unknown == {"gpt-made-up-0009"}  # not in endofmodel's data
    assert res.new_dates == ["2027-03-03"]
    assert res.date_models == {"2027-03-03": ["gpt-4.1", "gpt-made-up-0009"]}  # its table row
    text = page_watch.markdown([res])
    assert "`gpt-made-up-0009` **(not in endofmodel)**" in text and "1 changed" in text

    gone = run(state, WEEK1)
    assert gone.gone_ids == ["gpt-made-up-0009"] and gone.gone_dates == ["2027-03-03"]


def test_a_new_date_names_the_model_written_next_to_it():
    # A changelog in prose: the model is on the date's line, or in its paragraph.
    prose = (
        "**Decisions API**\n\n`pplx-flash-v1.2` is deprecated. It sunsets on December 28, 2026.\n\n"
        "Change to `pplx-flash-v1.3` before that date.\n\n"
        "`old-model-1` is deprecated.\nIt retires on 2027-01-05.\n\n"
        "Office hours move to January 9, 2027.\n"
    )
    near = page_watch.models_by_date(prose)
    assert near == {"2026-12-28": ["pplx-flash-v1.2"], "2027-01-05": ["old-model-1"]}
    # A whole table on one line tells nothing: the date is left without a model.
    row = " ".join(f"model-{n}" for n in range(9)) + " 2027-02-02"
    assert page_watch.models_by_date(row) == {}

    state = {}
    run(state, WEEK1)
    res = run(state, WEEK1 + "\n" + prose)
    assert res.date_models["2026-12-28"] == ["pplx-flash-v1.2"]
    items = page_watch.review_doc([res])["items"]
    dated = {(i["theirs"], i["model"]) for i in items if i["check"] == page_watch.NEW_DATE_CHECK}
    assert dated == {
        ("2026-12-28", "pplx-flash-v1.2"),
        ("2027-01-05", "old-model-1"),
    }  # 2027-01-09 has no model near it: not a finding
    assert all(i["model"] for i in items)
    assert "2026-12-28 (`pplx-flash-v1.2`)" in page_watch.markdown([res])

    # The date leaves the page: its model is taken from the snapshot of the run before.
    assert state[PAGES[0][1]]["date_models"]["2026-12-28"] == ["pplx-flash-v1.2"]
    gone = run(state, WEEK1)
    assert "2026-12-28" in gone.gone_dates
    items = page_watch.review_doc([gone])["items"]
    removed = {(i["theirs"], i["model"]) for i in items if i["check"] == page_watch.GONE_DATE_CHECK}
    assert removed == {
        ("2026-12-28", "pplx-flash-v1.2"),
        ("2027-01-05", "old-model-1"),
    }
    assert all(i["model"] for i in items)
    assert "2026-12-28 (`pplx-flash-v1.2`)" in page_watch.markdown([gone])
    # A snapshot written before models were kept has none: the date is reported without one.
    state[PAGES[0][1]].pop("date_models")
    state[PAGES[0][1]]["dates"].append("2027-08-08")
    assert run(state, WEEK1).date_models == {}


def test_a_failed_or_empty_page_keeps_the_last_snapshot():
    state = {}
    run(state, WEEK1)
    saved = json.dumps(state)

    def boom(url):
        raise OSError("timed out")

    res = page_watch.check(PAGES, state, set(), get=boom)[0]
    assert res.error == "timed out" and json.dumps(state) == saved
    res = run(state, "<html><body>Enable JavaScript</body></html>")
    assert "no model IDs" in res.error and json.dumps(state) == saved
    assert "Unreachable" in page_watch.markdown([res])


def test_recraft_ids_have_no_dash():
    text = "`recraftv2` and `recraftv2_vector` return an error after December 31, 2026."
    assert page_watch.model_ids(text) == {"recraftv2", "recraftv2_vector"}
    assert page_watch.models_by_date(text) == {"2026-12-31": ["recraftv2", "recraftv2_vector"]}


def test_bare_inkling_is_a_model_id_but_its_successors_are_not():
    assert page_watch.model_ids("`Inkling` (first generation)") == {"inkling"}
    for other in ("Inkling 2 Mini", "Inkling Small", "Inkling-Small", "thinkingmachines/Inkling"):
        assert "inkling" not in page_watch.model_ids(other)


def test_a_new_inkling_date_is_reported_with_its_model():
    url = "https://example.com/deprecations"
    row = "<tr>\n<td>{}</td>\n<td><code>Inkling</code> (first generation)</td>\n</tr>\n"
    page = "<html><body>" + "<p>About deprecations.</p>" * 40 + row + "</body></html>"
    state: dict = {}
    pages = [("thinkingmachines", url, "")]
    page_watch.check(pages, state, set(), get=lambda _: page.format("December 14, 2026"))
    [r] = page_watch.check(pages, state, set(), get=lambda _: page.format("January 20, 2027"))
    assert r.date_models == {"2027-01-20": ["inkling"], "2026-12-14": ["inkling"]}


def test_every_page_is_https_and_listed_once():
    urls = [url for _, url, _ in page_watch.PAGES]
    assert len(urls) == len(set(urls))
    assert all(u.startswith("https://") for u in urls)
    providers = {p for p, _, _ in page_watch.PAGES}
    data = {p.stem for p in (ROOT / "src/endofmodel/data").glob("*.json")} - {"schema"}
    # Every provider in the data has an official page watched, or a stated reason it doesn't.
    missing = data - providers - set(page_watch.COVERED_ELSEWHERE)
    assert not missing, f"add an official page to page_watch.PAGES for: {sorted(missing)}"
    assert set(page_watch.COVERED_ELSEWHERE) <= data  # no stale exemptions
    assert all(r.strip() for r in page_watch.COVERED_ELSEWHERE.values())  # each has a reason


def test_known_ids_include_derived_aliases(tmp_path):
    (tmp_path / "anthropic.json").write_text(
        json.dumps(
            {
                "provider": "anthropic",
                "snapshot_date": "2026-01-01",
                "models": [{"ids": ["claude-x-4-5-20250101"], "retires_on": None}],
            }
        )
    )
    known = page_watch.known_ids(tmp_path)
    assert {"claude-x-4-5-20250101", "claude-x-4-5"} <= known


def test_page_update_dates_and_site_navigation_are_not_page_content():
    # "Last updated" changes with any edit, and Google Cloud's sidebar lists model names
    # that come and go: neither should report a page as changed.
    raw = (
        "<html><body><nav><a>DeepSeek-V4.1-Flash-1017</a></nav>"
        "<p><code>m-1</code> retires on March 1, 2027.</p>"
        "<p>Last updated on December 10, 2026</p></body></html>"
    )
    text = page_watch.page_text(raw)
    assert "deepseek-v4.1-flash-1017" not in page_watch.model_ids(text)
    assert page_watch.dates(text) == {"2027-03-01"}


def test_a_model_endofmodel_lacks_asks_for_review(tmp_path, monkeypatch):
    # The daily PR merges itself unless review=true: a page showing an ID we have no entry
    # for needs a person to add it.
    state = tmp_path / "state.json"
    out = tmp_path / "github_output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    monkeypatch.setattr(page_watch, "PAGES", PAGES)
    real_check = page_watch.check
    monkeypatch.setattr(
        page_watch,
        "check",
        lambda p, st, known: real_check(p, st, known, get=lambda u: next(pages)),
    )
    pages = iter([WEEK1, WEEK2, WEEK2])
    page_watch.main(["--state", str(state), "--github-output"])  # first snapshot
    page_watch.main(["--state", str(state), "--github-output"])
    assert out.read_text().splitlines()[-1] == "review=true"  # gpt-made-up-0009 is new
    page_watch.main(["--state", str(state), "--github-output"])
    assert out.read_text().splitlines()[-1] == "review=false"  # nothing new since


def test_a_first_snapshot_still_reports_models_endofmodel_lacks():
    # A newly watched page has no earlier snapshot to compare with: its unknown IDs must
    # still reach a person, or the daily PR would merge without anyone adding them.
    res = run({}, WEEK2)  # gpt-made-up-0009 isn't in endofmodel; gpt-4.5-preview is
    assert res.first and "gpt-made-up-0009" in res.unknown
    assert "gpt-4.5-preview" not in res.unknown
    assert "`gpt-made-up-0009`" in page_watch.markdown([res])
