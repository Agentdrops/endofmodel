"""Build the published registry: ``registry/v1/registry.json`` and ``manifest.json``.

Installed copies of endofmodel (0.4.0+) download these two files from the ``main`` branch, so
merging a PR that changes ``src/endofmodel/data/*.json`` is all it takes to ship new data.
Run this after editing the data; CI fails if the published files are out of date.

    python scripts/build_registry.py           # write the files
    python scripts/build_registry.py --check   # exit 1 if they are out of date
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from endofmodel.remote import (  # noqa: E402
    BUNDLE_FILE,
    FORMAT,
    MANIFEST_FILE,
    build_bundle,
    validate_bundle,
)

DATA_DIR = ROOT / "src" / "endofmodel" / "data"
OUT_DIR = ROOT / "registry" / f"v{FORMAT}"


def build() -> tuple[bytes, bytes]:
    docs = [
        json.loads(p.read_text(encoding="utf-8"))
        for p in sorted(DATA_DIR.glob("*.json"))
        if p.name != "schema.json"
    ]
    raw, manifest = build_bundle(docs)
    validate_bundle(json.loads(raw))
    return raw, manifest


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true", help="exit 1 if the files are out of date")
    args = ap.parse_args(argv)

    raw, manifest = build()
    files = {OUT_DIR / BUNDLE_FILE: raw, OUT_DIR / MANIFEST_FILE: manifest}
    if args.check:
        stale = [p for p, data in files.items() if not p.is_file() or p.read_bytes() != data]
        for p in stale:
            print(f"out of date: {p.relative_to(ROOT)}", file=sys.stderr)
        if stale:
            print("Run: python scripts/build_registry.py", file=sys.stderr)
            return 1
        print("registry/ is up to date")
        return 0
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    for p, data in files.items():
        p.write_bytes(data)
        print(f"wrote {p.relative_to(ROOT)}")
    print(f"data_version {json.loads(manifest)['data_version']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
