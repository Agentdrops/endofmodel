#!/usr/bin/env python3
"""Watch every provider's official deprecation page, with no API keys.

Each run fetches the pages below (the plain Markdown copy where the site serves one), pulls
out the model IDs and dates each page mentions, and compares them with the previous run,
saved in ``.github/state/page-watch.json``. It reports, per page:

* **New on the page**: model IDs or dates that weren't there last time. An ID endofmodel has
  no entry for is marked, since it is most likely a new deprecation to add.
* **Gone from the page**: IDs or dates that were there last time.
* **Unreachable**: the page didn't load. Its previous snapshot is kept.

Like the cross-check, it **never writes model data**: a person reads the page and updates the
data file. Comparing IDs and dates, not the whole text, keeps layout changes quiet.

Usage::

    python -m scripts.sources.watch                      # check every page, update the state
    python -m scripts.sources.watch --report watch.md    # also write the report
    python -m scripts.sources.watch --no-save            # report only
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass, field
from html import unescape
from pathlib import Path

from endofmodel.registry import derived_aliases, normalize
from scripts.common import DATA_DIR, STATE_DIR, http_get, write_github_output

STATE = STATE_DIR / "page-watch.json"

# (provider, page people read, URL fetched). The fetched URL is the same page as Markdown where
# the site offers it: smaller, and no scripts.
PAGES = [
    ("openai", "https://developers.openai.com/api/docs/deprecations", ".md"),
    ("anthropic", "https://platform.claude.com/docs/en/about-claude/model-deprecations", ".md"),
    # Current models: a new one here belongs in anthropic.json's "active" list.
    ("anthropic", "https://platform.claude.com/docs/en/models/overview", ".md"),
    ("gemini", "https://ai.google.dev/gemini-api/docs/deprecations", ".md.txt"),
    # Google Cloud's Markdown copies lag the HTML by days (Dec 2026), so these read the HTML.
    (
        "vertex",
        "https://docs.cloud.google.com/gemini/platform/models/deprecations/partner-models",
        "",
    ),
    ("vertex", "https://docs.cloud.google.com/gemini/platform/models/model-versions", ""),
    (
        "vertex",
        "https://docs.cloud.google.com/gemini-enterprise-agent-platform/models/deprecations/open-models",
        "",
    ),
    (
        "bedrock",
        "https://docs.aws.amazon.com/bedrock/latest/userguide/model-lifecycle-legacy.html",
        ".md",
    ),
    (
        "azure",
        "https://learn.microsoft.com/en-us/azure/foundry/openai/concepts/model-retirement-schedule",
        "",
    ),
    (
        "azure",
        "https://learn.microsoft.com/en-us/azure/foundry/openai/concepts/model-retirement-schedule-gov",
        "",
    ),
    (
        "azure",
        "https://learn.microsoft.com/en-us/azure/foundry/concepts/model-lifecycle-retirement",
        "",
    ),
    ("azure", "https://learn.microsoft.com/en-us/azure/foundry/openai/concepts/retired-models", ""),
    ("mistral", "https://docs.mistral.ai/models", ""),
    ("groq", "https://console.groq.com/docs/deprecations", ".md"),
    ("fireworks", "https://docs.fireworks.ai/updates/changelog", ".md"),
    ("together", "https://docs.together.ai/docs/deprecations", ".md"),
    ("cohere", "https://docs.cohere.com/docs/deprecations", ".md"),
    # xAI moved its docs from docs.x.ai to docs.grok.com (the old address redirects).
    ("xai", "https://docs.grok.com/developers/models", ".md"),
    ("xai", "https://docs.grok.com/developers/release-notes", ".md"),
    ("deepseek", "https://api-docs.deepseek.com/updates", ".md"),
    ("perplexity", "https://docs.perplexity.ai/changelog/changelog", ".md"),
    ("qwen", "https://www.alibabacloud.com/help/en/model-studio/model-depreciation", ".md"),
    ("ai21", "https://docs.ai21.com/docs/jamba-foundation-models", ".md"),
    # Z.ai publishes no deprecation page: its release notes, migration guide, and the list of
    # model codes its chat API accepts (a model leaving that list is the signal).
    ("zai", "https://docs.z.ai/release-notes/new-released", ".md"),
    ("zai", "https://docs.z.ai/guides/overview/migrate-to-glm-new", ".md"),
    ("zai", "https://docs.z.ai/api-reference/llm/chat-completion", ".md"),
    ("moonshot", "https://platform.kimi.ai/docs/models", ".md"),
    ("moonshot", "https://platform.kimi.ai/docs/platform-changelog", ".md"),
    ("upstage", "https://console.upstage.ai/docs/models/history", ".md"),
    ("upstage", "https://console.upstage.ai/docs/resources/changelog", ".md"),
    ("inclusionai", "https://developer.ant-ling.com/en/docs/models/deprecation", ""),
    ("fish-audio", "https://docs.fish.audio/developer-guide/models-pricing/deprecations", ".md"),
    ("liquid", "https://docs.liquid.ai/lfm/help/deprecations", ".md"),
    ("nace-ai", "https://console.nace.ai/docs/drex/reference/models", ".md"),
    ("recraft", "https://www.recraft.ai/docs/api-reference/models/overview", ".md"),
    # Its .md address is a 404.
    (
        "thinkingmachines",
        "https://tinker-docs.thinkingmachines.ai/tinker/model-deprecations/",
        "",
    ),
]

# Providers with a data file but no page of their own in PAGES, and why. Every other data file
# must have at least one page above (tests/maintainer/test_page_watch.py checks this).
COVERED_ELSEWHERE = {
    "openrouter": "synced from OpenRouter's public model API (scripts/sync/openrouter.py)",
    "microsoft": "Microsoft's own models (Phi, MAI) retire through Azure Foundry: the azure pages",
}

_TOKEN = re.compile(r"[a-z0-9][a-z0-9._:@/-]{2,90}")
# IDs with no dash, which the rule in model_ids() would miss: Recraft joins its IDs with
# underscores ("recraftv2_vector"), and Thinking Machines' first model is just "Inkling" (not
# "Inkling-Small", "Inkling 2 Mini" or another host's "thinkingmachines/Inkling").
_NO_DASH_ID = re.compile(
    r"\brecraftv\d[a-z0-9_]*|(?<![\w./-])inkling(?![\w./-]|\s+(?:\d|small|interaction))"
)
_NOT_ID = re.compile(r"https?:|www\.|\.(?:com|ai|org|io|html?|md|png|svg|jpe?g|json)\b|^\d|/{2}")
_ISO = re.compile(r"\b(20\d\d)-(\d\d)-(\d\d)\b")
_MONTHS = "january february march april may june july august september october november december"
_LONG = re.compile(
    r"\b(" + "|".join(_MONTHS.split()) + r"|" + "|".join(m[:3] for m in _MONTHS.split()) + r")"
    r"\.? (\d{1,2}),? (20\d\d)\b"
)


def page_text(raw: str) -> str:
    """Readable text of a page: Markdown as is, HTML without tags, scripts, styles or the
    site's navigation (Google Cloud's sidebar lists model names that come and go)."""
    if "<html" not in raw[:2000].lower() and "<body" not in raw[:5000].lower():
        return raw
    raw = re.sub(r"(?is)<(script|style|noscript|svg|nav)\b[^>]*>.*?</\1>", " ", raw)
    return unescape(re.sub(r"<[^>]+>", " ", raw))


def model_ids(text: str) -> set:
    """Strings that look like model IDs: a letter, a digit and a dash, not a URL or file
    (or one of the few known IDs without a dash)."""
    out = set()
    for tok in _TOKEN.findall(text.lower()):
        tok = tok.strip("._:/-@")
        if (
            "-" in tok
            and re.search(r"[a-z]", tok)
            and re.search(r"\d", tok)
            and not _NOT_ID.search(tok)
            and not _ISO.fullmatch(tok)
        ):
            out.add(tok)
    return out | set(_NO_DASH_ID.findall(text.lower()))


# "Last updated on December 10, 2026": when the page was edited, not a model's date.
_UPDATED = re.compile(
    r"(?i)\b(?:last\s+)?(?:updated|modified)(?:\s+(?:at|on))?\W{0,4}"
    r"(?:20\d\d-\d\d-\d\d|[a-z]{3,9}\.? \d{1,2},? 20\d\d)"
)


def dates(text: str) -> set:
    """Dates on the page, as YYYY-MM-DD, leaving out when the page itself was updated."""
    text = _UPDATED.sub(" ", text)
    found = {f"{y}-{m}-{d}" for y, m, d in _ISO.findall(text)}
    months = _MONTHS.split()
    for name, day, year in _LONG.findall(text.lower()):
        month = next(i for i, m in enumerate(months, 1) if m.startswith(name))
        found.add(f"{year}-{month:02d}-{int(day):02d}")
    return found


# A line with more IDs than this is a whole table or page on one line: no help in telling
# which model a date belongs to.
_MAX_IDS_PER_DATE = 4


def models_by_date(text: str) -> dict:
    """``{date: [model IDs written next to it]}``: the IDs on the same line as the date (a
    table row, a sentence), else in the same paragraph. A date with no ID nearby, or with
    too many to tell, is left out."""
    out: dict = {}
    for block in re.split(r"\n\s*\n", text):
        in_block = dates(block)
        if not in_block:
            continue
        on_lines: dict = {}
        for line in block.splitlines():
            ids = model_ids(line)
            for d in dates(line):
                on_lines.setdefault(d, set()).update(ids)
        for d in in_block:
            ids = on_lines.get(d) or model_ids(block)
            if 0 < len(ids) <= _MAX_IDS_PER_DATE:
                out.setdefault(d, set()).update(ids)
    return {d: sorted(ids) for d, ids in out.items() if len(ids) <= _MAX_IDS_PER_DATE}


def known_ids(data_dir: Path = DATA_DIR) -> set:
    """Every model ID endofmodel has, in several spellings, to tell new IDs from known ones."""
    known = set()
    for path in data_dir.glob("*.json"):
        if path.name == "schema.json":
            continue
        doc = json.loads(path.read_text(encoding="utf-8"))
        listed = [{"ids": doc.get("active", [])}]
        for entry in doc.get("models", []) + listed:
            for mid in entry.get("ids", []):
                mid = mid.lower()
                known |= {mid, mid.split("/")[-1], normalize(mid)[0]}
                # The undated aliases lookups also answer for (claude-opus-4-5).
                known |= set(derived_aliases(doc["provider"], mid))
    return known


def fetch(url: str) -> str:
    return http_get(url)[0]


@dataclass
class PageResult:
    provider: str
    url: str
    error: str = ""
    first: bool = False
    new_ids: list = field(default_factory=list)
    gone_ids: list = field(default_factory=list)
    new_dates: list = field(default_factory=list)
    gone_dates: list = field(default_factory=list)
    unknown: set = field(default_factory=set)  # new IDs endofmodel has no entry for
    # {date: [model IDs written next to it on the page]}, where the page tells: for a new
    # date from the page as it is now, for a removed one from the previous snapshot.
    date_models: dict = field(default_factory=dict)

    @property
    def changed(self) -> bool:
        return bool(self.new_ids or self.gone_ids or self.new_dates or self.gone_dates)


def check(pages, state: dict, known: set, get=fetch):
    """Check ``pages`` against ``state`` (updated in place). Returns one result per page."""
    results = []
    for provider, url, suffix in pages:
        res = PageResult(provider, url)
        results.append(res)
        try:
            text = page_text(get(url + suffix))
        except Exception as exc:  # one page must never stop the others
            res.error = str(exc)[:200]
            continue
        ids, found_dates = model_ids(text), dates(text)
        near = models_by_date(text)
        if len(text) < 500 or not ids:
            # An error page or a page that now needs JavaScript: keep the last good snapshot.
            res.error = f"page loaded but shows no model IDs ({len(text)} characters)"
            continue
        old = state.get(url)
        # Only what the report compares: anything that changes every run (a hash of the HTML,
        # the date) would open a sync PR every run.
        state[url] = {
            "provider": provider,
            "ids": sorted(ids),
            "dates": sorted(found_dates),
            # Which models each date is written next to. Kept so that a date that later
            # leaves the page can still be reported with its model: by then the text is gone.
            "date_models": dict(sorted(near.items())),
        }
        if old is None:
            # No earlier snapshot to compare with: every ID on the page is new to the watch,
            # so the ones endofmodel lacks still need a person.
            res.first = True
            res.unknown = {i for i in ids if i not in known and normalize(i)[0] not in known}
            continue
        before_ids, before_dates = set(old.get("ids", [])), set(old.get("dates", []))
        res.new_ids = sorted(ids - before_ids)
        res.gone_ids = sorted(before_ids - ids)
        res.new_dates = sorted(found_dates - before_dates)
        res.gone_dates = sorted(before_dates - found_dates)
        was_near = old.get("date_models", {})
        res.date_models = {d: near[d] for d in res.new_dates if d in near}
        res.date_models.update({d: was_near[d] for d in res.gone_dates if d in was_near})
        res.unknown = {i for i in res.new_ids if i not in known and normalize(i)[0] not in known}
    return results


UNKNOWN_CHECK = "Official page names a model endofmodel doesn't have"
NEW_DATE_CHECK = "Official page shows a new date"
GONE_DATE_CHECK = "A date was removed from the official page"


def review_doc(results) -> dict:
    """Findings on the official pages for a person (scripts.checks.review), each linking to
    its page. Findings are scoped to their page: one that couldn't be read keeps its earlier
    findings, and the others are checked as usual."""
    items, checked = [], []
    checks = (UNKNOWN_CHECK, NEW_DATE_CHECK, GONE_DATE_CHECK)
    for r in results:
        if r.error:
            continue
        checked += [f"{c} @ {r.url}" for c in checks]
        rows = [(UNKNOWN_CHECK, i, None) for i in sorted(r.unknown)]
        # One row per model written next to the date. A date the page gives no model for is
        # not a finding (a person can't act on a date alone); it stays in the page report.
        rows += [(NEW_DATE_CHECK, m, d) for d in r.new_dates for m in r.date_models.get(d, [])]
        rows += [(GONE_DATE_CHECK, m, d) for d in r.gone_dates for m in r.date_models.get(d, [])]
        items += [
            {
                "check": check,
                "provider": r.provider,
                "model": model,
                "ours": None,
                "theirs": theirs,
                "url": r.url,
                "scope": r.url,
            }
            for check, model, theirs in rows
        ]
    return {"checked": checked, "items": items}


def _dated(r, some_dates: list) -> str:
    """The dates, each followed by the models written next to it, where known."""
    return ", ".join(d + "".join(f" (`{m}`)" for m in r.date_models.get(d, [])) for d in some_dates)


def markdown(results) -> str:
    changed = [r for r in results if r.changed]
    failed = [r for r in results if r.error]
    first = [r for r in results if r.first]
    out = [
        "## Official deprecation pages",
        "",
        f"Checked {len(results)} official pages, no API keys. {len(changed)} changed, "
        f"{len(failed)} unreachable. Read the page, then update the data file by hand.",
        "",
    ]
    for r in changed:
        out += [f"### {r.provider}: [{r.url}]({r.url})", ""]
        if r.new_ids:
            marked = [
                f"`{i}`" + (" **(not in endofmodel)**" if i in r.unknown else "") for i in r.new_ids
            ]
            out.append("- New model IDs: " + ", ".join(marked))
        if r.new_dates:
            out.append("- New dates: " + _dated(r, r.new_dates))
        if r.gone_ids:
            out.append("- No longer on the page: " + ", ".join(f"`{i}`" for i in r.gone_ids))
        if r.gone_dates:
            out.append("- Dates no longer on the page: " + _dated(r, r.gone_dates))
        out.append("")
    if failed:
        out += ["### Unreachable (previous snapshot kept)", ""]
        out += [f"- {r.provider}: {r.url} ({r.error})" for r in failed]
        out.append("")
    if first:
        out += [
            f"First snapshot recorded for {len(first)} page(s); changes show from next run.",
            "",
        ]
        for r in first:
            if r.unknown:
                out.append(
                    f"- {r.provider}: [{r.url}]({r.url}) names IDs endofmodel has no entry for: "
                    + ", ".join(f"`{i}`" for i in sorted(r.unknown))
                )
        if any(r.unknown for r in first):
            out.append("")
    if not (changed or failed or first):
        out += ["No changes since the last run.", ""]
    return "\n".join(out)


def main(argv: list | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--state", type=Path, default=STATE)
    ap.add_argument("--data-dir", type=Path, default=DATA_DIR)
    ap.add_argument("--report", type=Path, help="also write the report to this file")
    ap.add_argument("--no-save", action="store_true", help="don't update the state file")
    ap.add_argument(
        "--github-output",
        action="store_true",
        help="write review=true|false to $GITHUB_OUTPUT: true when a page shows a model ID "
        "endofmodel has no entry for (a person must add it, so the PR isn't merged by itself)",
    )
    ap.add_argument("--review-out", type=Path, help="write findings for a person here, as JSON")
    args = ap.parse_args(argv)

    state = json.loads(args.state.read_text(encoding="utf-8")) if args.state.exists() else {}
    results = check(PAGES, state, known_ids(args.data_dir))
    if not args.no_save:
        args.state.parent.mkdir(parents=True, exist_ok=True)
        args.state.write_text(json.dumps(state, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    text = markdown(results)
    print(text)
    if args.report:
        args.report.write_text(text, encoding="utf-8")
    if args.review_out:
        args.review_out.write_text(json.dumps(review_doc(results), indent=2) + "\n")
    if args.github_output:
        write_github_output(any(r.unknown for r in results), "review")
    return 0


if __name__ == "__main__":
    sys.exit(main())
