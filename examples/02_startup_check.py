"""Refuse to start if a configured model is retired or retires soon. No API key needed.

pip install endofmodel
"""

import os
import sys

import endofmodel

CHAT_MODEL = os.environ.get("CHAT_MODEL", "gpt-5-mini")
SUMMARY_MODEL = os.environ.get("SUMMARY_MODEL", "claude-opus-4-5-20251101")

try:
    statuses = endofmodel.assert_models_ok([CHAT_MODEL, SUMMARY_MODEL], fail_under_days=30)
except endofmodel.ModelExpiringError as err:
    print(err)
    for p in err.problems:
        print(f"set {p.model} to {p.replacement}")
    sys.exit(1)
# 1 model(s) retired or retiring soon:
#   - gpt-5-mini (openai) is deprecated and retires on 2026-12-11 (9 days left)
#     -> use gpt-6.1-terra [...]
# set gpt-5-mini to gpt-6.1-terra

print("All models OK")
# (with CHAT_MODEL=gpt-6-luna)
# All models OK
