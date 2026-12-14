#!/bin/sh
# Any CI that runs Python (GitLab, CircleCI, Jenkins, Buildkite...): the exit code is the gate.
#   0 passed, 1 a model is retired or retires within --fail-under-days, 2 usage error
set -e
pip install endofmodel

endofmodel scan . --fail-under-days 30                    # text report
endofmodel scan . --format sarif -o endofmodel.sarif      # SARIF 2.1.0 for code-review tools
endofmodel scan . --format json -o endofmodel.json        # for your own scripts

# To accept one line on purpose, add "endofmodel: ignore" anywhere on it:
#   LEGACY_MODEL = "gpt-4o-2024-05-13"  # endofmodel: ignore
