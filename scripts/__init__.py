"""Maintainer tools for endofmodel: data syncs, official-page parsing, audits, and the
registry build. Not shipped with the package.

Run them as modules from the repository root, for example::

    python -m scripts.sync.pages --dry-run

Importing this package puts the repository's ``src/`` first on ``sys.path``, so the tools
use the endofmodel code next to them even when it isn't installed.
"""

from __future__ import annotations

import sys
from pathlib import Path

_SRC = str(Path(__file__).resolve().parent.parent / "src")
if not sys.path or sys.path[0] != _SRC:
    # First, even if it is already further down: an installed endofmodel must not win.
    if _SRC in sys.path:
        sys.path.remove(_SRC)
    sys.path.insert(0, _SRC)
