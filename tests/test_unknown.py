"""Status.UNKNOWN: an ID shaped like a tracked provider's model that is on neither its
active list nor its deprecation list. Plus the guard's "model not found" handling."""

import json
import warnings

import httpx
import pytest

import endofmodel
from endofmodel import Status, check
from endofmodel.scan import fails, scan


@pytest.mark.parametrize(
    "model, status",
    [
        ("testco-alpha-2", Status.ACTIVE),  # on the active list
        ("testco-alpha-1", Status.RETIRED),  # on the deprecation list
        ("testco-alpha-9", Status.UNKNOWN),  # looks like testco, on neither list
        ("testco-alpha-2-typo", Status.UNKNOWN),
        ("TESTCO-ALPHA-9", Status.UNKNOWN),
        ("testco-gamma", Status.ACTIVE),  # not shaped like a testco model: untracked
        ("some-other-model", Status.ACTIVE),  # untracked provider: nothing announced
    ],
)
def test_check_status(model, status):
    assert check(model).status is status


def test_an_old_active_list_stops_marking_ids_unknown():
    from datetime import date, timedelta

    from conftest import TESTCO_FIXTURE

    # Count from the fixture's own date, so a run that crosses midnight stays on day 30.
    today = date.fromisoformat(TESTCO_FIXTURE["snapshot_date"])
    assert check("testco-alpha-9", today=today + timedelta(days=30)).status is Status.UNKNOWN
    # A month later a model released since could be missing from the list: no warning.
    assert check("testco-alpha-9", today=today + timedelta(days=31)).status is Status.ACTIVE
    assert check("testco-alpha-1", today=today + timedelta(days=31)).status is Status.RETIRED


def test_unknown_describe_and_is_ok():
    s = check("testco-alpha-9")
    assert s.provider == "testco" and not s.is_ok
    assert "testco-alpha-9" in s.describe() and "unknown" in s.describe().lower()


def test_unknown_does_not_fail_assert_models_ok():
    results = endofmodel.assert_models_ok(["testco-alpha-9"])
    assert results[0].status is Status.UNKNOWN


def test_scan_reports_unknown_without_failing(tmp_path_factory):
    root = tmp_path_factory.mktemp("src")
    (root / "app.py").write_text(
        'A = "testco-alpha-9"\nB = "testco-alpha-2"\nC = "testco-alpha-1"\n'
    )
    findings = {f.line: f for f in scan(root)}
    assert set(findings) == {1, 3}  # the active one is silent
    unknown = findings[1]
    assert unknown.status.status is Status.UNKNOWN and unknown.severity == "unknown"
    assert not fails(unknown, 30)


def test_cli_scan_unknown_exits_zero(tmp_path_factory, capsys):
    from endofmodel.cli import main

    root = tmp_path_factory.mktemp("src")
    (root / "app.py").write_text('A = "testco-alpha-9"\n')
    assert main(["scan", str(root)]) == 0
    assert "unknown" in capsys.readouterr().out


def test_sarif_and_annotations_for_unknown(tmp_path_factory):
    from endofmodel.report import to_github_annotations, to_sarif

    root = tmp_path_factory.mktemp("src")
    (root / "app.py").write_text('A = "testco-alpha-9"\n')
    findings = scan(root)
    result = to_sarif(findings, 30, "test")["runs"][0]["results"][0]
    assert result["ruleId"] == "unknown-model" and result["level"] == "warning"
    assert to_github_annotations(findings, 30)[0].startswith("::warning ")


def test_guard_warns_on_unknown_request(events):
    def ok(request):
        return httpx.Response(200, json={"model": json.loads(request.content)["model"]})

    client = endofmodel.http_client(transport=httpx.MockTransport(ok))
    with pytest.warns(endofmodel.UnknownModelWarning):
        client.post("https://api.example.com/v1/x", json={"model": "testco-alpha-9"})
    assert [e.kind for e in events] == ["unknown"]


# --------------------------------------------------------------------------- not found


def _not_found(body, status=404):
    def handle(request):
        return httpx.Response(status, json=body)

    return handle


ANTHROPIC_404 = {"type": "error", "error": {"type": "not_found_error", "message": "model: m"}}
OPENAI_404 = {
    "error": {
        "message": "The model `m` does not exist or you do not have access to it.",
        "type": "invalid_request_error",
        "code": "model_not_found",
    }
}


@pytest.mark.parametrize("body", [ANTHROPIC_404, OPENAI_404])
def test_guard_reports_model_not_found(events, body):
    client = endofmodel.http_client(transport=httpx.MockTransport(_not_found(body)))
    with pytest.warns(endofmodel.ModelNotFoundWarning, match="report"):
        client.post("https://api.example.com/v1/x", json={"model": "brand-new-model"})
    assert [e.kind for e in events] == ["not_found"]


def test_guard_ignores_unrelated_errors(events):
    body = {"error": {"type": "invalid_request_error", "message": "max_tokens: too large"}}
    client = endofmodel.http_client(transport=httpx.MockTransport(_not_found(body, 400)))
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        client.post("https://api.example.com/v1/x", json={"model": "brand-new-model"})
    assert events == []


def test_guard_known_retired_404_is_not_double_reported(events):
    client = endofmodel.http_client(transport=httpx.MockTransport(_not_found(ANTHROPIC_404)))
    with pytest.warns(endofmodel.RetiredModelWarning):
        client.post("https://api.example.com/v1/x", json={"model": "test-retired-model"})
    assert [e.kind for e in events] == ["retired"]


def test_translate_errors_raises_model_not_found():
    client = httpx.Client(transport=httpx.MockTransport(_not_found(OPENAI_404)))
    with pytest.raises(endofmodel.ModelNotFoundError, match="issues/new") as info:
        with endofmodel.translate_errors():
            r = client.post("https://api.example.com/v1/x", json={"model": "brand-new-model"})
            r.raise_for_status()
    assert info.value.model == "brand-new-model"


def test_translate_errors_still_raises_retired_for_known_models():
    client = httpx.Client(transport=httpx.MockTransport(_not_found(OPENAI_404)))
    with pytest.raises(endofmodel.ModelRetiredError):
        with endofmodel.translate_errors():
            r = client.post("https://api.example.com/v1/x", json={"model": "test-retired-model"})
            r.raise_for_status()
