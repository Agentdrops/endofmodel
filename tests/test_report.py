import json

import pytest

from endofmodel import scan
from endofmodel.cli import main
from endofmodel.report import to_github_annotations, to_sarif


@pytest.fixture
def project(tmp_path, monkeypatch):
    root = tmp_path / "repo"
    (root / "src").mkdir(parents=True)
    (root / "src" / "app.py").write_text(
        'A = "test-retired-model"\nB = "test-deprecated-model"\nC = "fine-model"\n'
    )
    (root / "README.md").write_text("Old: test-retired-model\n")
    monkeypatch.chdir(root)
    return root


def _results(sarif):
    return [
        (
            r["ruleId"],
            r["level"],
            r["locations"][0]["physicalLocation"]["artifactLocation"]["uri"],
            r["locations"][0]["physicalLocation"]["region"]["startLine"],
        )
        for r in sarif["runs"][0]["results"]
    ]


def test_sarif_levels_follow_the_gate(project):
    sarif = to_sarif(scan("."), fail_under_days=30, version="9.9.9")
    assert sarif["version"] == "2.1.0"
    driver = sarif["runs"][0]["tool"]["driver"]
    assert driver["name"] == "endofmodel" and driver["version"] == "9.9.9"
    assert {r["id"] for r in driver["rules"]} == {
        "retired-model",
        "deprecated-model",
        "unknown-model",
    }
    assert sorted(_results(sarif)) == [
        ("deprecated-model", "warning", "src/app.py", 2),  # retires in 2999: not failing
        ("retired-model", "error", "src/app.py", 1),
        ("retired-model", "note", "README.md", 1),  # docs never fail
    ]
    region = sarif["runs"][0]["results"][0]["locations"][0]["physicalLocation"]["region"]
    assert region["endColumn"] > region["startColumn"]


def test_sarif_deprecated_becomes_error_inside_window(project):
    sarif = to_sarif(scan("."), fail_under_days=10**6, version="x")
    assert ("deprecated-model", "error", "src/app.py", 2) in _results(sarif)


def test_github_annotations_and_escaping(project):
    lines = to_github_annotations(scan("."), fail_under_days=30)
    assert any(
        line.startswith("::error file=src/app.py,line=1,col=6,endColumn=24,") for line in lines
    )
    assert any(line.startswith("::notice file=README.md,") for line in lines)
    assert any(line.startswith("::warning ") for line in lines)
    for line in lines:
        props = line.split("::")[1]
        assert "title=Retired model%3A " in props or "title=Deprecated model%3A " in props
        assert "\n" not in line


def test_cli_sarif_to_file(project, capsys):
    assert main(["scan", "--format", "sarif", "-o", "out.sarif"]) == 1  # gate still applies
    assert capsys.readouterr().out == ""
    sarif = json.loads((project / "out.sarif").read_text())
    assert len(sarif["runs"][0]["results"]) == 3


def test_cli_github_format_prints_annotations_and_report(project, capsys):
    assert main(["scan", "src", "--format", "github"]) == 1
    out = capsys.readouterr().out
    assert "::error file=src/app.py,line=1" in out  # path relative to cwd, not to "src"
    assert "FAILED" in out


def test_cli_multiple_paths_for_pre_commit(project, capsys):
    assert main(["scan", "README.md"]) == 0  # docs only: reported, never fails
    assert main(["scan", "README.md", "src/app.py"]) == 1
    out = capsys.readouterr().out
    assert "src/app.py:1:" in out and "README.md:1:" in out


def test_cli_same_file_twice_is_reported_once(project, capsys):
    main(["scan", "src", "src/app.py", "--json"])
    data = json.loads(capsys.readouterr().out)
    assert len(data["findings"]) == 2
