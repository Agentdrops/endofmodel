"""Paths and HTTP helpers shared by the maintainer tools. Standard library only."""

from __future__ import annotations

import json
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "src" / "endofmodel" / "data"  # the hand-curated provider files
REGISTRY_DIR = ROOT / "registry"  # the published copy installed packages download
STATE_DIR = ROOT / ".github" / "state"  # what the weekly sync remembers between runs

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
