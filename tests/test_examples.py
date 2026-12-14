"""Keep the examples working as the API changes.

Examples that only need endofmodel are run. Examples that call a real API are run only
when their API key is set; otherwise they are just compiled.
"""

import os
import subprocess
import sys
from pathlib import Path

import pytest

EXAMPLES_DIR = Path(__file__).resolve().parent.parent / "examples"
EXAMPLES = sorted(EXAMPLES_DIR.glob("[0-9]*.py"))
# Examples that exit 1 on purpose when they find a problem (like a real startup check would).
MAY_EXIT_1 = {"02_startup_check.py"}
# Examples that call a real API: (package they import, API key they need).
NEEDS_API = {
    "03_openai.py": ("openai", "OPENAI_API_KEY"),
    "04_anthropic.py": ("anthropic", "ANTHROPIC_API_KEY"),
    "05_openrouter.py": ("openai", "OPENROUTER_API_KEY"),
    "06_alerts_and_errors.py": ("openai", "OPENAI_API_KEY"),
    "08_litellm.py": ("litellm", "OPENAI_API_KEY"),
    "09_langchain.py": ("langchain_openai", "OPENAI_API_KEY"),
}
# Examples that import an SDK but run without an API key (their live parts are skipped).
NEEDS_PACKAGE = {
    "10_other_providers.py": "openai",
}


@pytest.mark.parametrize("script", EXAMPLES, ids=lambda p: p.name)
def test_example_compiles(script):
    compile(script.read_text(), str(script), "exec")


@pytest.mark.parametrize("script", EXAMPLES, ids=lambda p: p.name)
def test_example_runs(script):
    env = dict(os.environ)
    env.pop("ENDOFMODEL_REGISTRY_DIR", None)  # use the real bundled registry
    if script.name in NEEDS_API:
        package, key = NEEDS_API[script.name]
        pytest.importorskip(package)
        if not os.environ.get(key):
            pytest.skip(f"calls a real API; set {key} to run it")
    if script.name in NEEDS_PACKAGE:
        pytest.importorskip(NEEDS_PACKAGE[script.name])
    proc = subprocess.run(
        [sys.executable, str(script)], capture_output=True, text=True, env=env, timeout=120
    )
    allowed = {0, 1} if script.name in MAY_EXIT_1 else {0}
    assert proc.returncode in allowed, proc.stdout + proc.stderr
    assert "Traceback" not in proc.stderr, proc.stderr


def test_all_examples_listed_in_readme():
    readme = (EXAMPLES_DIR / "README.md").read_text()
    for script in EXAMPLES + sorted((EXAMPLES_DIR / "ci").iterdir()):
        assert script.name in readme, script.name
