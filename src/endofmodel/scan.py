"""Static scan: find deprecated / retired model IDs written in a codebase."""

from __future__ import annotations

import os
import re
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from .core import GONE, ModelStatus, Status, check
from .platforms import SCAN_ID_PATTERNS, SCAN_PREFIX
from .registry import get_registry

DEFAULT_EXTENSIONS = {
    ".py",
    ".ipynb",
    ".js",
    ".mjs",
    ".cjs",
    ".ts",
    ".tsx",
    ".jsx",
    ".go",
    ".rb",
    ".java",
    ".kt",
    ".rs",
    ".cs",
    ".php",
    ".json",
    ".yaml",
    ".yml",
    ".toml",
    ".ini",
    ".cfg",
    ".env",
    ".md",
    ".txt",
    ".sh",
}
SKIP_DIRS = {
    ".git",
    ".hg",
    ".svn",
    "node_modules",
    ".venv",
    "venv",
    "env",
    "__pycache__",
    "dist",
    "build",
    ".tox",
    ".nox",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    "site-packages",
    ".next",
    ".idea",
    ".vscode",
}
DOC_EXTENSIONS = {".md", ".txt"}
# In source code a model ID is only reported inside a string literal ("gpt-4o", 'o1', `o1`),
# so variable names and comments that look like model IDs are not. Config files, shell
# scripts and docs often hold IDs unquoted, so every match counts there.
QUOTED_ONLY_EXTENSIONS = (
    DEFAULT_EXTENSIONS
    - DOC_EXTENSIONS
    - {
        ".json",
        ".yaml",
        ".yml",
        ".toml",
        ".ini",
        ".cfg",
        ".env",
        ".sh",
    }
)
QUOTES = "\"'`"
# A line holding this marker (any case, space after the colon optional) is not reported.
IGNORE_MARKER = re.compile(r"endofmodel:\s*ignore\b", re.IGNORECASE)
_PROVIDER_COLON = re.compile(r"[\w.\-]+:$")
MAX_FILE_BYTES = 2_000_000


@dataclass(frozen=True)
class Finding:
    path: str
    line: int
    column: int
    model: str
    status: ModelStatus
    is_doc: bool

    @property
    def severity(self) -> str:
        s = self.status
        if self.is_doc:
            return "info"
        if s.status is Status.UNKNOWN:
            return "unknown"
        if s.status in GONE:
            return "retired"
        if s.days_left is not None and s.days_left <= 30:
            return "critical"
        if s.days_left is not None and s.days_left <= 90:
            return "warn"
        return "info"


_PLAIN_WORD = re.compile(r"[a-z]+")


def _pattern() -> re.Pattern:
    registry = get_registry()
    # A model named with one plain word (Cohere's "command", OpenAI's old "ada") is too common
    # a word to find in free text; check() still knows it.
    ids = sorted(
        (i for i in registry.all_ids() if not _PLAIN_WORD.fullmatch(i)), key=len, reverse=True
    )
    # Exact IDs first, then the ID shapes of providers whose active models are tracked, so an
    # ID on none of their lists is still found (and reported as unknown).
    alternation = "|".join(
        [*(re.escape(i) for i in ids), *registry.id_patterns(), *SCAN_ID_PATTERNS]
    )
    # a model ID must not be glued to other ID characters: "o1" must not match "o1-mini",
    # "gpt-4" must not match "gpt-4o" or "gpt-4.1", but "gpt-4." at a sentence end is fine.
    # Allowed around it: a "provider/" or "models/" prefix, a Bedrock ARN and/or inference
    # profile prefix ("us.", "global."...), a Vertex version ("@20250929") and a Bedrock
    # context-window variant (":200k").
    return re.compile(
        rf"(?<![\w.\-])(?:openrouter/)?(?:(?:models|openai|anthropic|google|gemini|azure)/)?"
        rf"{SCAN_PREFIX}"
        rf"((?:{alternation})(?:@[a-z0-9.]+)?)(?::\d+k)?"
        rf"(?![\w\-]|\.\w)",
        re.IGNORECASE,
    )


def _is_quoted(line: str, start: int, end: int) -> bool:
    """True if ``line[start:end]`` sits right inside quotes. A ``provider:`` prefix inside the
    quotes is allowed (``"openai:gpt-4o"``, as in pydantic-ai). A closing quote may be escaped
    (``\\"``), as in Python source stored inside a notebook's JSON."""
    prefix = _PROVIDER_COLON.search(line, 0, start)
    if prefix:
        start = prefix.start()
    if start == 0 or line[start - 1] not in QUOTES:
        return False
    if line[end : end + 1] == "\\":
        end += 1
    return end < len(line) and line[end] in QUOTES


def iter_files(root: Path, extensions: set) -> Iterator[Path]:
    if root.is_file():
        yield root
        return
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS and not d.endswith(".egg-info")]
        for name in filenames:
            p = Path(dirpath) / name
            if p.suffix.lower() in extensions or name.startswith(".env"):
                yield p


def scan(
    path: str | os.PathLike, *, extensions: set | None = None, today: date | None = None
) -> list[Finding]:
    """Scan a file or folder. Returns findings for deprecated/retired models only."""
    root = Path(path)
    exts = extensions or DEFAULT_EXTENSIONS
    pattern = _pattern()
    today = today or date.today()
    findings: list[Finding] = []
    for file in iter_files(root, exts):
        try:
            if file.stat().st_size > MAX_FILE_BYTES:
                continue
            text = file.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        suffix = file.suffix.lower()
        is_doc = suffix in DOC_EXTENSIONS
        quoted_only = suffix in QUOTED_ONLY_EXTENSIONS and not file.name.startswith(".env")
        for lineno, line in enumerate(text.splitlines(), start=1):
            if IGNORE_MARKER.search(line):
                continue
            for m in pattern.finditer(line):
                if quoted_only and not _is_quoted(line, m.start(), m.end()):
                    continue
                model = m.group(1)
                status = check(m.group(0), today=today)
                if status.status is Status.ACTIVE:
                    continue
                rel = str(file.relative_to(root)) if root.is_dir() else str(file)
                findings.append(Finding(rel, lineno, m.start(1) + 1, model, status, is_doc))
    sort_findings(findings)
    return findings


def fails(finding: Finding, fail_under_days: int) -> bool:
    """True if this finding should fail the build: a retired model, or one retiring within
    ``fail_under_days``. Documentation-only mentions never fail."""
    if finding.is_doc:
        return False
    s = finding.status
    if s.status in GONE:
        return True
    return s.days_left is not None and s.days_left <= fail_under_days


def gate(findings: list[Finding], fail_under_days: int) -> bool:
    """True if the build should fail (see :func:`fails`)."""
    return any(fails(f, fail_under_days) for f in findings)


SEVERITY_ORDER = {"retired": 0, "critical": 1, "warn": 2, "unknown": 3, "info": 4}


def sort_findings(findings: list[Finding]) -> list[Finding]:
    """Sort in place, worst first, then by file and line; returns the list."""
    findings.sort(key=lambda f: (SEVERITY_ORDER[f.severity], f.path, f.line))
    return findings
