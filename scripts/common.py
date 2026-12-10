"""Paths and HTTP helpers shared by the maintainer tools. Standard library only."""

from __future__ import annotations

import json
import os
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "src" / "endofmodel" / "data"  # the hand-curated provider files
REGISTRY_DIR = ROOT / "registry"  # the published copy installed packages download
STATE_DIR = ROOT / ".github" / "state"  # what the daily sync remembers between runs

USER_AGENT = "endofmodel-maintainer (+https://github.com/Agentdrops/endofmodel)"


def http_get(url: str, *, timeout: float = 30, headers: dict | None = None) -> tuple[str, str]:
    """``(body, content_type)`` of a GET request. Raises on network and HTTP errors."""
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 (https URLs only)
        body = resp.read().decode("utf-8", errors="replace")
        return body, resp.headers.get("Content-Type", "")


def get_json(url: str, *, timeout: float = 30, headers: dict | None = None):
    """The parsed JSON body of a GET request."""
    return json.loads(http_get(url, timeout=timeout, headers=headers)[0])


def dump(doc: dict) -> str:
    """A data file's text, as every tool writes it (round-trips byte for byte)."""
    return json.dumps(doc, indent=2, ensure_ascii=False) + "\n"


def write_github_output(flag: bool, name: str = "hold") -> None:
    """Set a true/false step output for the workflow (``hold=true``: hold the PR), when run
    in Actions."""
    path = os.environ.get("GITHUB_OUTPUT")
    if path:
        with open(path, "a", encoding="utf-8") as out:
            out.write(f"{name}={'true' if flag else 'false'}\n")
