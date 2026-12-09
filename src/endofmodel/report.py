"""Machine-readable scan output: SARIF 2.1.0 and GitHub Actions workflow annotations.

SARIF is what GitHub code scanning (and most other code-review tools) ingest; uploaded
results appear as alerts on the exact lines of a pull request. Workflow annotations need no
setup at all: GitHub shows them inline in the PR's "Files changed" view.
"""

from __future__ import annotations

from .core import Status
from .scan import Finding, fails

SARIF_SCHEMA = "https://json.schemastore.org/sarif-2.1.0.json"
HELP_URI = "https://github.com/Agentdrops/endofmodel#ci-gate"

RULES = {
    "retired-model": {
        "name": "RetiredModel",
        "short": "Retired LLM model",
        "full": "This model ID has been retired by its provider: requests fail, or are "
        "silently served by a different model.",
        "level": "error",
    },
    "deprecated-model": {
        "name": "DeprecatedModel",
        "short": "Deprecated LLM model",
        "full": "This model ID is deprecated and has a retirement date (or one is coming). "
        "Migrate to the replacement before it stops working.",
        "level": "warning",
    },
    "unknown-model": {
        "name": "UnknownModel",
        "short": "Unknown LLM model",
        "full": "This ID looks like a model from a provider whose models endofmodel tracks, "
        "but it is on none of that provider's lists. It may be a typo, or a retired model "
        "missing from endofmodel's data.",
        "level": "warning",
    },
}

_TITLE = {"retired-model": "Retired", "deprecated-model": "Deprecated", "unknown-model": "Unknown"}


def rule_id(f: Finding) -> str:
    if f.status.status is Status.UNKNOWN:
        return "unknown-model"
    retired = f.status.status in (Status.RETIRED, Status.REDIRECTED)
    return "retired-model" if retired else "deprecated-model"


def level(f: Finding, fail_under_days: int) -> str:
    """``error`` if it fails the gate, ``note`` for docs, ``warning`` otherwise."""
    if fails(f, fail_under_days):
        return "error"
    return "note" if f.is_doc else "warning"


def _uri(path: str) -> str:
    return path.replace("\\", "/").removeprefix("./")


def to_sarif(findings: list[Finding], fail_under_days: int, version: str) -> dict:
    rules = [
        {
            "id": rid,
            "name": r["name"],
            "shortDescription": {"text": r["short"]},
            "fullDescription": {"text": r["full"]},
            "helpUri": HELP_URI,
            "defaultConfiguration": {"level": r["level"]},
            "properties": {"tags": ["llm", "deprecation", "maintainability"]},
        }
        for rid, r in RULES.items()
    ]
    results = []
    for f in findings:
        s = f.status
        results.append(
            {
                "ruleId": rule_id(f),
                "level": level(f, fail_under_days),
                "message": {"text": s.describe()},
                "locations": [
                    {
                        "physicalLocation": {
                            "artifactLocation": {"uri": _uri(f.path), "uriBaseId": "%SRCROOT%"},
                            "region": {
                                "startLine": f.line,
                                "startColumn": f.column,
                                "endColumn": f.column + len(f.model),
                            },
                        }
                    }
                ],
                "properties": {
                    "model": f.model,
                    "provider": s.provider,
                    "status": s.status.value,
                    "retires_on": s.retires_on.isoformat() if s.retires_on else None,
                    "days_left": s.days_left,
                    "replacement": s.replacement,
                },
            }
        )
    return {
        "$schema": SARIF_SCHEMA,
        "version": "2.1.0",
        "runs": [
            {
                "tool": {
                    "driver": {
                        "name": "endofmodel",
                        "version": version,
                        "informationUri": "https://github.com/Agentdrops/endofmodel",
                        "rules": rules,
                    }
                },
                "results": results,
            }
        ],
    }


def _escape_data(value: str) -> str:
    return value.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


def _escape_property(value: str) -> str:
    return _escape_data(value).replace(":", "%3A").replace(",", "%2C")


_COMMAND = {"error": "error", "warning": "warning", "note": "notice"}


def to_github_annotations(findings: list[Finding], fail_under_days: int) -> list[str]:
    """One ``::error file=...,line=...::message`` workflow command per finding."""
    lines = []
    for f in findings:
        s = f.status
        title = f"{_TITLE[rule_id(f)]} model: {f.model}"
        props = ",".join(
            f"{k}={_escape_property(str(v))}"
            for k, v in (
                ("file", _uri(f.path)),
                ("line", f.line),
                ("col", f.column),
                ("endColumn", f.column + len(f.model)),
                ("title", title),
            )
        )
        cmd = _COMMAND[level(f, fail_under_days)]
        lines.append(f"::{cmd} {props}::{_escape_data(s.describe())}")
    return lines
