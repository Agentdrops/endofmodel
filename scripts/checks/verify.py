#!/usr/bin/env python3
"""Check every entry in the data against the official page it cites. No API keys.

For each model entry, fetch its ``notice_url`` (else the file's ``source_url``), find the
model ID on the page, and check that the same table row, list item or passage shows the
entry's ``retires_on`` date (and ``deprecated_on``, when set). OpenRouter-sourced entries
are checked against OpenRouter's public model list (``expiration_date``).

Each entry ends up as one of:

* ``ok``          the ID and the date are on the page, together
* ``date``        the ID is on the page, but the date isn't next to it
* ``id``          the ID isn't on the page
* ``page``        the page didn't load
* ``no-date``     the entry has no retirement date (deprecated, date not announced): the ID
                  must still be on the page

It never changes data. Usage::

    python -m scripts.checks.verify                     # every provider
    python -m scripts.checks.verify --provider openai   # one provider
    python -m scripts.checks.verify --report verify.md --json verify.json
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from dataclasses import asdict, dataclass
from datetime import date
from html import unescape
from pathlib import Path

from scripts.common import DATA_DIR, http_get
from scripts.sources.tables import parse_dates

# The bare URL lists only models with text output.
OPENROUTER_API = "https://openrouter.ai/api/v1/models?output_modalities=all"
_cache: dict = {}


def _get(url: str) -> tuple[str, str]:
    return http_get(url, timeout=40)


def fetch_page(url: str, markdown: bool = True) -> str:
    """Page text: the site's Markdown copy when it serves one (and ``markdown``), else the HTML."""
    url = url.split("#")[0]
    key = url if markdown else ("html", url)
    if key in _cache:
        return _cache[key]
    text = None
    candidates = []
    if markdown and not url.endswith(".md"):
        candidates = [url.rstrip("/") + ".md", url + ".md.txt"]
    for cand in [*candidates, url]:
        try:
            body, ctype = _get(cand)
        except Exception:
            continue
        if cand != url and "markdown" not in ctype and "text/plain" not in ctype:
            continue
        text = body
        break
    if text is None:
        raise OSError(f"could not load {url}")
    _cache[key] = text
    return text


class Row(str):
    """A block that is one row of a table with a column per field (model, dates, ...): the
    unit that holds one model's dates. Two-cell rows are left out: they are key/value cards
    ("| Model ID | claude-3-opus |"), whose dates sit on other rows of the same card."""


def _row(text: str, cells: int) -> str:
    return Row(text) if cells >= 3 else text


def blocks(text: str) -> list:
    """The page cut into units that belong together: table rows, list items, paragraphs.

    The site's navigation is dropped: a sidebar names models (Google Cloud's does) that
    would otherwise pair with dates elsewhere on the page."""
    text = re.sub(r"(?is)<(script|style|noscript|svg|nav)\b[^>]*>.*?</\1>", " ", text)
    out = []
    for tr in re.findall(r"(?is)<tr.*?</tr>", text):
        out.append(_row(_plain(tr), len(re.findall(r"(?i)<t[dh][\s>]", tr))))
    for li in re.findall(r"(?is)<li.*?</li>", text):
        out.append(_plain(li))
    # Google's {% table %}: one block per row.
    for table in re.findall(r"(?s)\{% table %\}(.*?)\{% /table %\}", text):
        out += [Row(_plain(g)) for g in re.split(r"\n\s*---\s*\n", table)]
    # AWS key/value lists: one block per model bullet, region lines kept with it.
    for b in re.split(r"\n(?=- \*\*)", text):
        if "**Model ID:**" in b:
            out.append(_plain(b))
    plain = _plain(text, keep_lines=True)
    for line in plain.splitlines():
        if line.strip():
            if line.lstrip().startswith("|"):
                out.append(
                    _row(line, sum(1 for c in line.strip().strip("|").split("|") if c.strip()))
                )
            else:
                out.append(line)
    # Changelog entries: a bold date line, then the entry, up to the next bold date.
    for entry in re.split(r"\n(?=\*\*20\d\d-\d\d-\d\d\*\*\s*\n)", text):
        if re.match(r"\*\*20\d\d-\d\d-\d\d\*\*", entry.strip()):
            out.append(_plain(entry))
    # Sections, heading to heading: a notice often dates the announcement in its first line
    # and lists the models in a table below.
    for section in re.split(r"\n(?=#{1,4} )", plain):
        if section.strip():
            out.append(re.sub(r"\s+", " ", section))
    for section in re.split(r"(?i)<h[1-4][^>]*>", text):
        if section.strip():
            out.append(_plain(section))
    # Paragraphs (a heading and the text after it often carry the model and the date).
    for para in re.split(r"\n\s*\n", plain):
        if para.strip():
            out.append(re.sub(r"\s+", " ", para))
    return sorted(out, key=len)  # smallest unit first: a row before its whole section


def _plain(text: str, keep_lines: bool = False) -> str:
    text = re.sub(r"(?i)<br\s*/?>|</(?:p|div|h\d|li|tr)>", "\n", text)
    text = re.sub(r"<[^>]+>", " ", text)
    text = unescape(text).replace("\\", "")
    if keep_lines:
        return "\n".join(re.sub(r"[ \t]+", " ", ln) for ln in text.splitlines())
    return re.sub(r"\s+", " ", text)


def _id_pattern(model_id: str, in_links: bool = False) -> re.Pattern:
    # in_links: the page names models only in links (".../models/fireworks/kimi-k2p6").
    before = r"(?<![a-z0-9._-])" if in_links else r"(?<![a-z0-9._/-])"
    return re.compile(before + re.escape(model_id) + r"(?![a-z0-9_]|[.-][a-z0-9])", re.I)


def spellings(provider: str, model_id: str) -> list:
    """Ways the page may write the ID: as is, without a host prefix, Vertex's ``@`` form,
    Azure's model and version in separate columns."""
    out = [(model_id, None)]
    if "/" in model_id and provider not in ("together", "fireworks", "groq"):
        out.append((model_id.split("/")[-1], None))
    if provider == "fireworks" and model_id.startswith("accounts/fireworks/models/"):
        out.append((model_id.split("/")[-1], None))
    m = re.fullmatch(r"(.+?)-(\d{8}|\d{3})$", model_id)
    if provider == "vertex" and m:
        out.append((f"{m[1]}@{m[2]}", None))
    m = re.fullmatch(r"(.+?)-(20\d\d-\d\d-\d\d|\d{4}|\d{3})$", model_id)
    if provider == "azure" and m:
        out.append((m[1], m[2]))  # "gpt-4o" with version "2024-05-13" in the same row
    return out


@dataclass
class Result:
    provider: str
    ids: list
    url: str
    retires_on: str | None
    deprecated_on: str | None
    status: str
    detail: str = ""


# A model ID with a date in it ("gpt-4o-2024-05-13"): the date names the snapshot, it isn't
# a lifecycle date.
_DATED_ID = re.compile(r"[a-z0-9._/]*[a-z][a-z0-9._/-]*-20\d\d-\d\d-\d\d\b", re.I)


def _dates(text: str) -> set:
    """The dates in ``text``, leaving out those that are part of a model ID.

    A changelog entry under a dated heading ("## November 4, 2025", "**April 2024**") often
    leaves the year out ("shut down on December 9th"): such a date is the first one on or
    after the heading's, within a year of it. Only a date that opens the block counts as its
    heading: a release date in a sentence ("launched on January 1, 2025") anchors nothing."""
    text = _DATED_ID.sub(" ", text)
    found = set(parse_dates(text))
    start = _heading_date(text)
    if start:
        for m in _NO_YEAR.finditer(text):
            month_no = _MONTHS.index(m[1].lower()[:3]) + 1
            for year in (start.year, start.year + 1):
                try:
                    d = date(year, month_no, int(m[2]))
                except ValueError:  # February 29 in a year that has none: try the next
                    continue
                if d >= start:
                    found.add(d)
                    break
    return found


def _heading_date(text: str) -> date | None:
    """The date ``text`` opens with, after heading or bold markers or "Date:": "## November
    4, 2025", "**April 2024**" (its first day), "## Date: 2026-09-10"."""
    head = text[_HEADING_START.match(text).end() :]
    full = _FULL_DATE.match(head)
    if full and parse_dates(full[0]):
        return parse_dates(full[0])[0]
    month = _MONTH_YEAR.match(head)
    if month:
        return date(int(month[2]), _MONTHS.index(month[1].lower()[:3]) + 1, 1)
    return None


# What may come before a heading's date: Markdown heading or bold markers, "Date:".
_HEADING_START = re.compile(r"(?i)\s*(?:[#*>|-]+\s*)*(?:date:\s*)?")
# A full date: "2026-09-10", "November 4, 2025", "4 November 2025".
_FULL_DATE = re.compile(
    r"(?i)\d{4}-\d{2}-\d{2}|[a-z]{3,9}\.?,? \d{1,2}(?:st|nd|rd|th)?,? \d{4}"
    r"|\d{1,2}(?:st|nd|rd|th)? [a-z]{3,9},? \d{4}"
)
_MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
# "**April 2024**": a changelog heading that names only the month.
_MONTH_YEAR = re.compile(r"(?i)\b(" + "|".join(_MONTHS) + r")[a-z]* (20\d\d)\b")
# "December 9th", "May 14": a month and day with no year after them.
_NO_YEAR = re.compile(
    r"(?i)\b(" + "|".join(_MONTHS) + r")[a-z]*\.? (\d{1,2})(?:st|nd|rd|th)?\b(?!,? ?\d{4})"
)


# "Release date: August 22, 2024", "launched on 2024-08-22": when a model came out, not a
# lifecycle date. A model card listing only that is no evidence about retirement dates.
_RELEASED = re.compile(
    r"(?i)\b(?:release|launch)(?:d|ed)?(?:\s+date)?(?:\s+on)?\W{0,8}"
    r"(?:[A-Z][a-z]{2,8}\.?\s+\d{1,2},?\s+\d{4}|\d{4}-\d{2}-\d{2})"
)


def _lifecycle_dates(text: str) -> set:
    """The dates in ``text`` that aren't release dates."""
    return _dates(_RELEASED.sub(" ", text))


def _flat(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().lower()


def check_entry(provider: str, entry: dict, page_blocks: list, url: str) -> Result:
    """``ok`` needs a block, smallest first, that holds the ID and every date of the entry.

    A block doesn't count if it contains a smaller block (the ID's own table row, list item
    or notice) that names the ID with dates, none of them the entry's: then the matching
    date belongs to some other model in the same section. A release date alone doesn't
    make a block the ID's own row: it says when the model came out, not when it retires.
    """
    retires = entry.get("retires_on")
    deprecated = entry.get("deprecated_on")
    res = Result(provider, entry["ids"], url, retires, deprecated, "id")
    want = {date.fromisoformat(d) for d in (retires, deprecated) if d}
    seen_dates = set()
    found_id = False
    for model_id in entry["ids"]:
        for spelling, version in spellings(provider, model_id.lower()):
            pat = _id_pattern(spelling, in_links=provider == "fireworks" and "/" not in spelling)
            own_rows = []  # smaller blocks naming the ID with dates, but not this entry's
            for b in page_blocks:  # smallest first
                if not pat.search(b) or (version and version not in b):
                    continue
                found_id = True
                dates = _dates(b)
                seen_dates |= dates
                if not dates:
                    # The ID's own row with no date: a date elsewhere in its section belongs
                    # to some other model, so no enclosing block may vouch for this entry.
                    if isinstance(b, Row):
                        own_rows.append(_flat(b))
                    continue
                flat = _flat(b)
                if want and want <= dates and not any(r in flat for r in own_rows):
                    res.status, res.detail = "ok", f"row ({len(b)} chars): {b[:160]}"
                    return res
                if not dates & want and _lifecycle_dates(b):
                    # Names the ID with lifecycle dates, none of them ours.
                    own_rows.append(_flat(_id_line(b, pat)))
    if not found_id:
        res.detail = "none of the IDs is on the page"
        return res
    if not want:
        res.status, res.detail = "no-date", "on the page; no dates to check"
        return res
    res.status = "date"
    near = sorted(d.isoformat() for d in seen_dates)
    res.detail = f"dates next to the ID: {', '.join(near[:8]) or 'none'}"
    return res


def _id_line(block: str, pat: re.Pattern) -> str:
    """The line of ``block`` that names the ID (the whole block when it is one line)."""
    for line in block.splitlines():
        if pat.search(line) and _dates(line):
            return line
    return block


def _from_openrouter(entry: dict, doc: dict) -> bool:
    """Whether an entry's dates come from OpenRouter: its own notice says so, or, with no
    notice, its file's source does. A file synced from OpenRouter can hold hand-added
    entries that cite the provider's own page (inclusionai.json's Ant Ling rows)."""
    url = entry.get("notice_url") or doc.get("source_url") or ""
    return str(url).startswith("https://openrouter.ai")


def verify_openrouter(provider: str, entries: list, models: list) -> list:
    by_id = {m["id"].lower(): m for m in models}
    out = []
    for entry in entries:
        res = Result(provider, entry["ids"], OPENROUTER_API, entry.get("retires_on"), None, "id")
        hits = [by_id[i.lower()] for i in entry["ids"] if i.lower() in by_id]
        if not hits:
            # Gone from the list: fine once the expiry has passed (OpenRouter drops it then).
            if entry.get("retires_on") and entry["retires_on"] <= date.today().isoformat():
                res.status, res.detail = "ok", "past its expiry and no longer listed"
            else:
                res.detail = "not in OpenRouter's model list"
            out.append(res)
            continue
        exp = hits[0].get("expiration_date")
        if exp and str(exp)[:10] == entry.get("retires_on"):
            res.status, res.detail = "ok", f"expiration_date {exp}"
        else:
            res.status, res.detail = "date", f"OpenRouter says expiration_date={exp}"
        out.append(res)
    return out


def verify(data_dir: Path = DATA_DIR, only: str | None = None) -> list:
    results = []
    models = None
    for path in sorted(data_dir.glob("*.json")):
        if path.name == "schema.json":
            continue
        doc = json.loads(path.read_text(encoding="utf-8"))
        provider = doc["provider"]
        if only and provider != only:
            continue
        entries = doc.get("models", [])
        via_openrouter = [e for e in entries if _from_openrouter(e, doc)]
        if via_openrouter:
            if models is None:
                try:
                    body, _ = _get(OPENROUTER_API)
                    models = json.loads(body)["data"]
                except Exception as exc:  # one failed fetch must not stop the audit
                    models = exc
            if isinstance(models, Exception):
                results += [
                    Result(
                        provider,
                        e["ids"],
                        OPENROUTER_API,
                        e.get("retires_on"),
                        e.get("deprecated_on"),
                        "page",
                        str(models)[:120],
                    )
                    for e in via_openrouter
                ]
            else:
                results += verify_openrouter(provider, via_openrouter, models)
        for entry in entries:
            if _from_openrouter(entry, doc):
                continue
            url = (entry.get("notice_url") or doc.get("source_url") or "").split("#")[0]
            try:
                page = fetch_page(url)
            except Exception as exc:
                results.append(
                    Result(
                        provider,
                        entry["ids"],
                        url,
                        entry.get("retires_on"),
                        entry.get("deprecated_on"),
                        "page",
                        str(exc)[:120],
                    )
                )
                continue
            res = check_entry(provider, entry, _blocks(page), url)
            if res.status not in ("ok", "no-date"):
                res = _recheck_on_html(provider, entry, page, url) or res
            results.append(res)
    return results


def _blocks(page: str) -> list:
    key = ("blocks", page)
    if key not in _cache:
        _cache[key] = blocks(page)
    return _cache[key]


def _recheck_on_html(provider: str, entry: dict, page: str, url: str) -> Result | None:
    """The entry checked against the page's HTML, when that confirms it (``ok``, or
    ``no-date`` for an entry without dates whose ID the HTML has).

    A site's Markdown copy can lag its HTML by days (Google Cloud's did in Dec 2026), so an
    entry the Markdown copy doesn't confirm gets a second look at the live page."""
    try:
        html_page = fetch_page(url, markdown=False)
    except Exception:
        return None
    if html_page == page:
        return None
    res = check_entry(provider, entry, _blocks(html_page), url)
    if res.status not in ("ok", "no-date"):
        return None
    res.detail = "HTML page (its Markdown copy differs): " + res.detail
    return res


def markdown(results: list) -> str:

    counts = Counter(r.status for r in results)
    out = [
        "## Data checked against official pages",
        "",
        f"{len(results)} entries: " + ", ".join(f"{k} {v}" for k, v in sorted(counts.items())),
        "",
    ]
    for status, title in [
        ("page", "Page didn't load"),
        ("id", "ID not on the cited page"),
        ("date", "Date not next to the ID"),
    ]:
        rows = [r for r in results if r.status == status]
        if not rows:
            continue
        out += [
            f"### {title} ({len(rows)})",
            "",
            "| Provider | IDs | retires_on | deprecated_on | Detail | Page |",
            "|---|---|---|---|---|---|",
        ]
        out += [
            f"| {r.provider} | `{'`, `'.join(r.ids[:3])}` | {r.retires_on} | {r.deprecated_on} | "
            f"{r.detail.replace('|', '/')[:140]} | {r.url} |"
            for r in rows
        ]
        out.append("")
    return "\n".join(out)


def main(argv: list | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--data-dir", type=Path, default=DATA_DIR)
    ap.add_argument("--provider")
    ap.add_argument("--report", type=Path)
    ap.add_argument("--json", type=Path)
    args = ap.parse_args(argv)
    results = verify(args.data_dir, args.provider)
    text = markdown(results)
    print(text)
    if args.report:
        args.report.write_text(text, encoding="utf-8")
    if args.json:
        args.json.write_text(json.dumps([asdict(r) for r in results], indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
