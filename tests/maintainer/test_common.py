"""Shared paths of the maintainer tools: every default location must exist."""

from scripts import common
from scripts.checks import crosscheck, guard, verify
from scripts.sources import watch
from scripts.sync import anthropic, openrouter, pages


def test_shared_paths_exist():
    for path in (common.DATA_DIR, common.REGISTRY_DIR, common.STATE_DIR):
        assert path.is_dir(), path


def test_every_tool_defaults_to_the_shared_paths():
    assert anthropic.DATA_FILE.is_file() and anthropic.DATA_FILE.parent == common.DATA_DIR
    for state in (watch.STATE, crosscheck.SEEN):
        assert state.is_file() and state.parent == common.STATE_DIR, state
    for module in (openrouter, pages, watch, guard, verify):
        assert module.DATA_DIR == common.DATA_DIR
