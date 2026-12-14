#!/bin/sh
# Any CI that runs Python (GitLab, CircleCI, Jenkins, Buildkite...): the exit code is the gate.
#   0 passed, 1 a model is retired or retires within --fail-under-days, 2 usage error
set -e
pip install endofmodel

# Write the reports first. Every scan exits 1 when the gate fails, so accept 1 here (still
# stop on 2, a usage error) and let the last command decide the job.
endofmodel scan . --fail-under-days 30 --format sarif -o endofmodel.sarif || [ $? -eq 1 ]
endofmodel scan . --fail-under-days 30 --format json -o endofmodel.json || [ $? -eq 1 ]

endofmodel scan . --fail-under-days 30                    # text report; fails the job

# To accept one line on purpose, add "endofmodel: ignore" anywhere on it:
#   LEGACY_MODEL = "gpt-4o-2024-05-13"  # endofmodel: ignore
