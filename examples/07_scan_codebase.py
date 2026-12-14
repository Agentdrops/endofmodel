"""Find deprecated model IDs in a codebase, and decide whether CI should fail.

pip install endofmodel

CLI equivalent (exits 1 when the build should fail):
    endofmodel scan ./src --fail-under-days 30
    endofmodel scan ./src --format sarif -o endofmodel.sarif   # or --format json

GitHub Action, pre-commit and other CI setups: see examples/ci/.
"""

import sys
import tempfile
from pathlib import Path

import endofmodel
from endofmodel.scan import gate

if len(sys.argv) > 1:
    root = Path(sys.argv[1])
else:
    root = Path(tempfile.mkdtemp())
    (root / "app.py").write_text(
        'CHAT = "gpt-4o-2024-05-13"\n'
        'FAST = "gpt-6-luna"\n'
        'LEGACY = "gpt-4o-2024-05-13"  # endofmodel: ignore\n'  # skipped on purpose
    )
    (root / "config.yaml").write_text("model: gpt-5-mini\n")
    (root / "README.md").write_text("We used to run gpt-4o-2024-05-13.\n")

findings = endofmodel.scan(root)
for f in findings:
    print(f"[{f.severity}] {f.path}:{f.line} {f.model} -> {f.status.replacement}")
# [retired] app.py:1 gpt-4o-2024-05-13 -> gpt-5.6-sol
# [critical] config.yaml:1 gpt-5-mini -> gpt-6.1-terra
# [info] README.md:1 gpt-4o-2024-05-13 -> gpt-5.6-sol

print("fail build:", gate(findings, fail_under_days=30))
# fail build: True
