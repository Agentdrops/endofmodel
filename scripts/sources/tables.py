"""Read the deprecation tables on official provider pages into rows.

Each page is Markdown (pipe tables, Google's ``{% table %}`` lists, AWS's key/value lists) or
HTML (``<table>``). Every table becomes rows of ``{header: cell text}``; ``records()`` then
picks the model, retirement date, deprecation date and replacement columns by their headers.
Pages without such tables (changelogs written as prose) yield nothing.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from html import unescape

_MONTHS = [
    "january",
    "february",
    "march",
    "april",
    "may",
    "june",
    "july",
    "august",
    "september",
    "october",
    "november",
    "december",
]
_ISO = re.compile(r"\b(20\d\d)-(\d\d)-(\d\d)\b")
_LONG = re.compile(
    r"\b(" + "|".join(m[:3] for m in _MONTHS) + r")[a-z]*\.? (\d{1,2})(?:st|nd|rd|th)?,? (20\d\d)\b"
)
_US_NUMERIC = re.compile(r"\b(\d{1,2})/(\d{1,2})/(\d{2}|\d{4})\b")  # Groq: 09/21/26
_DAY_FIRST = re.compile(
    r"\b(\d{1,2}) (" + "|".join(m[:3] for m in _MONTHS) + r")[a-z]*,? (20\d\d)\b"
)


def parse_dates(text: str) -> list:
    """Every full date in ``text`` (ISO, "March 3, 2027" or "3 March 2027"), in order."""
    found = []
    low = text.lower()
    for m in _ISO.finditer(low):
        try:
            found.append((m.start(), date(int(m[1]), int(m[2]), int(m[3]))))
        except ValueError:
            pass
    for m in _LONG.finditer(low):
        month = [x[:3] for x in _MONTHS].index(m[1][:3]) + 1
        try:
            found.append((m.start(), date(int(m[3]), month, int(m[2]))))
        except ValueError:  # "February 30, 2027": a typo on the page, not a date
            pass
    for m in _DAY_FIRST.finditer(low):
        month = [x[:3] for x in _MONTHS].index(m[2][:3]) + 1
        try:
            found.append((m.start(), date(int(m[3]), month, int(m[1]))))
        except ValueError:
            pass
    for m in _US_NUMERIC.finditer(low):
        year = int(m[3]) + (2000 if len(m[3]) == 2 else 0)
        try:
            found.append((m.start(), date(year, int(m[1]), int(m[2]))))
        except ValueError:
            pass
    return [d for _, d in sorted(found, key=lambda x: x[0])]


def _clean(cell: str) -> str:
    cell = re.sub(r"(?is)<br\s*/?>", " ", cell)
    cell = re.sub(r"<[^>]+>", " ", cell)
    cell = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", cell)  # Markdown links -> text
    cell = unescape(cell).replace("\\", "")
    return re.sub(r"\s+", " ", cell).strip()


def _pipe_tables(text: str):
    lines = text.splitlines()
    i = 0
    while i < len(lines) - 1:
        head, sep = lines[i].strip(), lines[i + 1].strip()
        if head.startswith("|") and re.fullmatch(r"\|?\s*:?-{1,}:?\s*(\|\s*:?-{1,}:?\s*)*\|?", sep):
            headers = [_clean(c) for c in head.strip("|").split("|")]
            rows = []
            i += 2
            while i < len(lines) and lines[i].strip().startswith("|"):
                cells = [_clean(c) for c in lines[i].strip().strip("|").split("|")]
                rows.append(dict(zip(headers, cells, strict=False)))
                i += 1
            yield headers, rows
        else:
            i += 1


def _html_tables(text: str):
    for table in re.findall(r"(?is)<table.*?</table>", text):
        trs = re.findall(r"(?is)<tr.*?</tr>", table)
        if not trs:
            continue
        headers = [_clean(c) for c in re.findall(r"(?is)<th[^>]*>(.*?)</th>", trs[0])]
        if not headers:
            continue
        rows = []
        for tr in trs[1:]:
            cells = [_clean(c) for c in re.findall(r"(?is)<t[dh][^>]*>(.*?)</t[dh]>", tr)]
            if cells:
                rows.append(dict(zip(headers, cells, strict=False)))
        yield headers, rows


def _markdoc_tables(text: str):
    """Google's ``{% table %}`` blocks: bullet cells, rows separated by ``---``."""
    for block in re.findall(r"(?s)\{% table %\}(.*?)\{% /table %\}", text):
        groups = [g for g in re.split(r"\n\s*---\s*\n", block) if g.strip()]
        parsed = []
        for g in groups:
            cells, cur = [], None
            for line in g.splitlines():
                m = re.match(r"\s*\* ?(.*)$", line)
                if m:
                    if cur is not None:
                        cells.append(cur)
                    cur = m[1]
                elif cur is not None and line.strip():
                    cur += " " + line.strip()
            if cur is not None:
                cells.append(cur)
            parsed.append([_clean(c) for c in cells])
        if len(parsed) > 1:
            headers = parsed[0]
            yield headers, [dict(zip(headers, cells, strict=False)) for cells in parsed[1:]]


def _key_value_lists(text: str):
    """AWS's lists: ``- **Model ID:** x`` / ``- **EOL date:** y`` under one bullet per model.
    A model with several region lines gives one row per line."""
    for block in re.split(r"\n(?=- \*\*)", text):
        if "**Model ID:**" not in block:
            continue
        base, regional = {}, []
        for line in block.splitlines():
            pairs = re.findall(r"\*\*([^*:]+):\*\*\s*([^/*]+?)(?=\s*/\s*\*\*|$)", line)
            if not pairs:
                continue
            fields = {_clean(k): _clean(v) for k, v in pairs}
            if "Regions" in fields and len(fields) > 1:
                regional.append(fields)
            else:
                base.update(fields)
        rows = [{**base, **r} for r in regional] or [base]
        yield sorted({k for r in rows for k in r}), rows


def tables(text: str):
    """Every table on the page as ``(headers, rows)``."""
    yield from _pipe_tables(text)
    yield from _html_tables(text)
    yield from _markdoc_tables(text)
    yield from _key_value_lists(text)


# Which column is which, by header. A column holding the API ID ("API", "API endpoint", "Model
# ID") wins over one holding a display name ("Model").
_API_ID = re.compile(r"^(?:api(?: model name| endpoint)?|model id|api model name)$", re.I)
_STATUS = re.compile(r"^(?:status|current state|state|lifecycle)$", re.I)
_MODEL = re.compile(
    r"^(?:model(?: id| name)?|api model name|deprecated model|affected model(?: or feature)?|"
    r"original model|model id)$",
    re.I,
)
_RETIRE = re.compile(
    r"(?<!training )(shutdown|retirement|retire|removal|eol|end of life|stop service|discontinu)",
    re.I,
)
_DEPRECATE = re.compile(r"(deprecat|legacy date|notice date|announce)", re.I)
_REPLACE = re.compile(r"(replacement|alternative|upgrade|redirects to)", re.I)
_VERSION = re.compile(r"^(version|snapshot)$", re.I)


@dataclass
class Record:
    ids: list
    retires_on: date | None
    deprecated_on: date | None = None
    replacement: str | None = None
    row: dict = field(default_factory=dict)
    status: str = ""


def only_ids(cell: str) -> bool:
    """True when ``cell`` names models and nothing else: "`a`, `b` and `c`", not
    "Fine-tuning on `babbage-002`" (a feature of the model, with its own date)."""
    rest = re.sub(r"`[^`]*`", " ", cell)
    if rest == cell:  # no backticks: the whole cell must look like IDs
        rest = re.sub(r"[A-Za-z0-9][A-Za-z0-9._:@/-]*[0-9-][A-Za-z0-9._:@/-]*", " ", cell)
    rest = re.sub(r"\((?:[^()]*)\)", " ", rest)  # "(alias: ...)", "(2025-04-14)"
    return not re.sub(r"(?i)\b(?:and|or)\b|[\s,;/&*+—–-]", "", rest)


def model_ids_in(cell: str) -> list:
    """Model IDs in a cell: backticked text if any, else words that look like IDs."""
    ticked = re.findall(r"`([^`\s]+)`", cell)
    words = ticked or [w for w in re.split(r"[\s,;]+", cell) if w]
    out = []
    for w in words:
        w = w.strip("()[]*.,;:").lower()
        # A backticked word is an ID even without a digit or dash (Cohere's `summarize`);
        # loose words need one, so plain prose ("Model", "None") isn't taken for an ID.
        shaped = bool(ticked) or re.search(r"\d|-", w)
        if re.fullmatch(r"[a-z0-9][a-z0-9._:@/-]*", w) and shaped and len(w) > 2:
            if not re.fullmatch(r"[\d.:-]+", w) and w not in out:
                out.append(w)
    return out


def _column(headers, pattern, exclude=()):
    for h in headers:
        if h not in exclude and pattern.search(h):
            return h
    return None


_HEADING = re.compile(r"(?im)^ {0,3}(#{1,6})[ \t]+(.*)$|<h([1-6])[^>]*>(.*?)</h\3>")
_TUNING = re.compile(r"(?i)fine[- ]?tun|training")


def drop_tuning_sections(text: str) -> str:
    """Remove fine-tuning sections: a "Fine-tuning" or "Training" heading and everything
    under it, up to the next heading of the same or a higher level. Their tables date when
    a model stops being a fine-tuning base (Together's "Deprecation history > Fine-tuning"),
    not when it stops serving requests."""
    out, cut_level, pos = [], None, 0
    for m in _HEADING.finditer(text):
        level = len(m[1]) if m[1] else int(m[3])
        title = re.sub(r"<[^>]+>", "", m[2] if m[1] else m[4])
        if cut_level is not None and level > cut_level:
            continue  # a subsection of the dropped section
        if cut_level is None:
            out.append(text[pos : m.start()])
        cut_level = level if _TUNING.search(title) else None
        pos = m.start()
    if cut_level is None:
        out.append(text[pos:])
    return "".join(out)


def records(text: str, join_version: bool = False) -> list:
    """Rows with a model column and a retirement or deprecation date column, as Records."""
    out = []
    for headers, rows in tables(drop_tuning_sections(text)):
        if any("training" in h.lower() for h in headers):
            continue  # fine-tuning schedules, not the model's own
        model = next((h for h in headers if _API_ID.match(h.strip())), None) or next(
            (h for h in headers if _MODEL.match(h.strip())), None
        )
        if model is None:
            continue
        status = next((h for h in headers if _STATUS.match(h.strip())), None)
        retire = _column(headers, _RETIRE, exclude={model})
        deprecate = _column(headers, _DEPRECATE, exclude={model, retire})
        if retire is None and deprecate is None:
            continue
        replace = _column(headers, _REPLACE, exclude={model, retire, deprecate})
        version = next((h for h in headers if _VERSION.match(h.strip())), None)
        for row in rows:
            if status and row.get(status, "").lower().startswith("active"):
                continue  # a current model's tentative date is not a deprecation
            if not only_ids(row.get(model, "")):
                continue
            ids = model_ids_in(row.get(model, ""))
            if version and join_version:
                versions = re.findall(
                    r"\b20\d\d-\d\d-\d\d\b|\b\d{4}\b|\b\d{3,4}\b", row.get(version, "")
                )
                if len(ids) == 1 and versions:
                    ids = [f"{ids[0]}-{v}" for v in versions] + ids
            if not ids:
                continue
            retires = parse_dates(row.get(retire, "")) if retire else []
            deprecated = parse_dates(row.get(deprecate, "")) if deprecate else []
            repl_cell = row.get(replace, "") if replace else ""
            repl = model_ids_in(repl_cell) if repl_cell and only_ids(repl_cell) else []
            out.append(
                Record(
                    ids=ids,
                    # Regional schedules: the earliest date is when it first stops working.
                    retires_on=min(retires) if retires else None,
                    deprecated_on=min(deprecated) if deprecated else None,
                    replacement=repl[0] if len(repl) == 1 else None,
                    row=row,
                    status=row.get(status, "") if status else "",
                )
            )
    return out
