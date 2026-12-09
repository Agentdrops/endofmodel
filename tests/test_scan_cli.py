import json

import pytest

from endofmodel import scan
from endofmodel.cli import main
from endofmodel.scan import gate


@pytest.fixture
def project(tmp_path):
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "llm.py").write_text(
        'MODEL = "test-retired-model"\n'
        'OTHER = os.getenv("M", "test-deprecated-model")\n'
        'FINE = "test-deprecated-model-extra"  # different ID, must not match\n'
        'GW = "openai/test-retired-model"\n'
    )
    (tmp_path / "config.yaml").write_text("model: test-tba-model\n")
    (tmp_path / "README.md").write_text("We used to call test-retired-model.\n")
    (tmp_path / "node_modules").mkdir()
    (tmp_path / "node_modules" / "x.js").write_text('"test-retired-model"')
    return tmp_path


def test_scan_finds_models(project):
    findings = scan(project)
    got = {(f.path, f.line, f.model) for f in findings}
    assert ("app/llm.py", 1, "test-retired-model") in got
    assert ("app/llm.py", 2, "test-deprecated-model") in got
    assert ("app/llm.py", 4, "test-retired-model") in got
    assert ("config.yaml", 1, "test-tba-model") in got
    assert not any(f.line == 3 for f in findings if f.path == "app/llm.py")
    assert not any("node_modules" in f.path for f in findings)
    doc = [f for f in findings if f.path == "README.md"]
    assert doc and doc[0].is_doc and doc[0].severity == "info"
    assert findings[0].severity == "retired"  # sorted most severe first


def test_gate(project):
    findings = scan(project)
    assert gate(findings, 30) is True
    only_docs = [f for f in findings if f.is_doc]
    assert gate(only_docs, 30) is False


def test_scan_single_file(project):
    assert len(scan(project / "config.yaml")) == 1


def test_cli_scan_exit_codes(project, tmp_path_factory, capsys):
    assert main(["scan", str(project)]) == 1
    out = capsys.readouterr().out
    assert "app/llm.py:1" in out and "FAILED" in out

    clean = tmp_path_factory.mktemp("clean")
    (clean / "a.py").write_text('MODEL = "some-current-model"\n')
    assert main(["scan", str(clean)]) == 0
    assert "No deprecated" in capsys.readouterr().out


def test_cli_scan_json(project, capsys):
    main(["scan", str(project), "--json"])
    data = json.loads(capsys.readouterr().out)
    assert data["failed"] is True
    assert {"path", "line", "severity", "status", "replacement"} <= set(data["findings"][0])


def test_cli_check(capsys):
    assert main(["check", "test-deprecated-model"]) == 0
    assert main(["check", "test-retired-model"]) == 1
    assert main(["check", "test-retired-model", "--json"]) == 1
    out = capsys.readouterr().out
    assert '"status": "retired"' in out


def test_cli_list(capsys):
    assert main(["list", "--provider", "openai"]) == 0
    assert "test-deprecated-model" in capsys.readouterr().out
    assert main(["list", "--upcoming", "30", "--json"]) == 0
    json.loads(capsys.readouterr().out)


def test_cli_version(capsys):
    with pytest.raises(SystemExit):
        main(["--version"])
    assert "endofmodel" in capsys.readouterr().out


def test_code_files_match_only_quoted_ids(tmp_path_factory):
    tmp_path = tmp_path_factory.mktemp("src")
    # Reported false positives: a variable named like a model, and a comment about one.
    (tmp_path / "app.py").write_text(
        "test-retired-model = load()\n"
        "# moved off test-retired-model last month\n"
        'MODEL = "test-retired-model"\n'
        "CFG = 'anthropic/test-retired-model'\n"
        'agent = Agent("openai:test-retired-model")\n'
        "x = foo:test-retired-model\n"
    )
    (tmp_path / "app.go").write_text("var m = `test-retired-model`\n")
    (tmp_path / "nb.ipynb").write_text(
        '{"source": ["model = \\"test-retired-model\\"\\n", "test-retired-model = 1\\n"]}\n'
    )
    got = {(f.path, f.line) for f in scan(tmp_path)}
    assert got == {("app.py", 3), ("app.py", 4), ("app.py", 5), ("app.go", 1), ("nb.ipynb", 1)}


def test_config_files_still_match_unquoted_ids(tmp_path_factory):
    tmp_path = tmp_path_factory.mktemp("src")
    (tmp_path / ".env").write_text("MODEL=test-retired-model\n")
    (tmp_path / "run.sh").write_text("MODEL=test-retired-model python app.py\n")
    (tmp_path / "c.toml").write_text("model = test-retired-model\n")
    assert {f.path for f in scan(tmp_path)} == {".env", "run.sh", "c.toml"}


def test_ignore_comment_silences_a_line(tmp_path_factory):
    tmp_path = tmp_path_factory.mktemp("src")
    (tmp_path / "app.py").write_text(
        'OLD = "test-retired-model"  # endofmodel: ignore\nNEW = "test-retired-model"\n'
    )
    (tmp_path / "c.yaml").write_text("model: test-retired-model  # endofmodel:ignore\n")
    (tmp_path / "a.js").write_text('const m = "test-retired-model"; // ENDOFMODEL: IGNORE\n')
    got = {(f.path, f.line) for f in scan(tmp_path)}
    assert got == {("app.py", 2)}
