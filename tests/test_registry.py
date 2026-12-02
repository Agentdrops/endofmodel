import json
from datetime import date
from importlib import resources

import pytest

jsonschema = pytest.importorskip("jsonschema")

DATA = resources.files("endofmodel") / "data"
SCHEMA = json.loads((DATA / "schema.json").read_text())
FILES = sorted(p for p in DATA.iterdir() if p.name.endswith(".json") and p.name != "schema.json")


@pytest.mark.parametrize("path", FILES, ids=lambda p: p.name)
def test_registry_file_valid(path):
    doc = json.loads(path.read_text())
    jsonschema.validate(doc, SCHEMA)
    assert path.name == f"{doc['provider']}.json"

    seen = set()
    for m in doc["models"]:
        for d in ("deprecated_on", "retires_on"):
            if m.get(d):
                date.fromisoformat(m[d])
        if m.get("deprecated_on") and m.get("retires_on"):
            assert m["deprecated_on"] <= m["retires_on"], m
        for i in m["ids"]:
            assert i == i.strip(), f"whitespace in id {i!r}"
            assert i.lower() not in seen, f"duplicate id {i!r} in {path.name}"
            seen.add(i.lower())


def test_providers_bundled():
    names = {p.name for p in FILES}
    assert {"openai.json", "anthropic.json", "gemini.json"} <= names
