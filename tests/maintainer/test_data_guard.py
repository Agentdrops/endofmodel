"""Safety rules that hold a suspicious bot update (scripts.checks.guard)."""

import json
from datetime import date

from scripts.checks import guard as data_guard

TODAY = date(2026, 12, 10)


def doc(provider, *entries):
    return {
        "provider": provider,
        "models": [{"ids": list(ids), "retires_on": r} for ids, r in entries],
    }


def test_guard_passes_additions_and_later_dates():
    before = {"openai.json": doc("openai", (["gpt-a"], "2026-12-01"))}
    after = {
        "openai.json": doc("openai", (["gpt-a"], "2027-01-01"), (["gpt-b"], "2027-02-01")),
        "new.json": doc("new", (["x"], None)),
    }
    f = data_guard.compare(before, after)
    assert not f.hold and "All passed" in f.markdown()


def test_guard_holds_disappeared_earlier_shrunk_and_removed():
    before = {
        "openai.json": doc("openai", (["gpt-a"], "2026-12-01"), (["gpt-b", "gpt-b-1"], None)),
        "mistral.json": doc("mistral", (["m"], None)),
    }
    after = {"openai.json": doc("openai", (["gpt-a"], "2026-11-01"))}
    f = data_guard.compare(before, after)
    assert f.hold
    assert f.removed_files == ["mistral.json"]
    assert f.shrank == [("openai", 2, 1)]
    assert f.disappeared == [("openai", "gpt-b"), ("openai", "gpt-b-1")]
    assert f.earlier == [("openai", "gpt-a", "2026-12-01", "2026-11-01")]
    assert f.markdown().startswith("## HOLD")


def test_guard_cli_compares_folders(tmp_path, monkeypatch):
    import shutil

    base = tmp_path / "base"
    shutil.copytree(data_guard.DATA_DIR, base)
    new = tmp_path / "new"
    shutil.copytree(data_guard.DATA_DIR, new)
    out = tmp_path / "gh_output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    # Unchanged real data: nothing to hold.
    assert (
        data_guard.main(["--base-dir", str(base), "--data-dir", str(new), "--github-output"]) == 0
    )
    assert out.read_text() == "hold=false\n"
    # A model removed from the real data: held, and --strict fails.
    doc = json.loads((new / "anthropic.json").read_text())
    doc["models"].pop()
    (new / "anthropic.json").write_text(json.dumps(doc))
    args = ["--base-dir", str(base), "--data-dir", str(new), "--github-output", "--strict"]
    assert data_guard.main(args) == 1
    assert out.read_text().endswith("hold=true\n")


def test_guard_holds_a_sharp_drop_in_an_active_list():
    old = {
        "openrouter.json": {
            "provider": "openrouter",
            "active": [f"a/m{i}" for i in range(50)],
            "models": [],
        }
    }
    small = {
        "openrouter.json": {
            "provider": "openrouter",
            "active": [f"a/m{i}" for i in range(48)],
            "models": [],
        }
    }
    big = {
        "openrouter.json": {
            "provider": "openrouter",
            "active": [f"a/m{i}" for i in range(30)],
            "models": [],
        }
    }
    assert not data_guard.compare(old, small).hold  # a few models leaving is normal
    f = data_guard.compare(old, big)
    assert f.active_dropped == [("openrouter", 50, 30)] and "dropped sharply" in f.markdown()
