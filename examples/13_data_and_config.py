"""See which deprecation data is in use, get new data, and add your own entries.

pip install endofmodel

No API key needed. refresh() downloads two public JSON files from GitHub (nothing about
you or your code is sent); it never raises, even offline.
"""

import json
import os
import tempfile
from pathlib import Path

import endofmodel

info = endofmodel.data_info()
print(info.describe(), "| age:", info.age_days, "days | stale:", info.is_stale)
# registry 2026-12-13.3cc7e44b (bundled with the package) | age: 1 days | stale: False

# The library never downloads on its own unless ENDOFMODEL_AUTO_UPDATE=1. Ask for it:
result = endofmodel.refresh()  # at most once a day; refresh(force=True) to skip the wait
print(result.status, result.data_version)  # updated | current | skipped | offline | failed
# updated 2026-12-13.3cc7e44b

# Add or override entries: point ENDOFMODEL_REGISTRY_DIR at a folder of JSON files in the
# same format as endofmodel's own data (src/endofmodel/data/schema.json). Useful for your
# own fine-tunes, internal gateways, or a date you know before the data does.
folder = Path(tempfile.mkdtemp())
(folder / "internal.json").write_text(
    json.dumps(
        {
            "provider": "internal",
            "snapshot_date": "2026-12-01",
            "source_url": "https://wiki.example.com/llm-models",
            "models": [
                {
                    "ids": ["support-bot-v1"],
                    "deprecated_on": "2026-12-01",
                    "retires_on": "2027-03-31",
                    "replacement": "support-bot-v2",
                    "notice_url": "https://wiki.example.com/llm-models#support-bot-v1",
                }
            ],
        }
    )
)
os.environ["ENDOFMODEL_REGISTRY_DIR"] = str(folder)  # usually set in the environment
endofmodel.reload()  # only needed because the variable changed after the data was loaded
print(endofmodel.check("support-bot-v1").describe())
# support-bot-v1 (internal) is deprecated and retires on 2027-03-31 (107 days left)
#   -> use support-bot-v2 [...]

# Other settings (environment variables):
#   ENDOFMODEL_OFFLINE=1          never download new data
#   ENDOFMODEL_AUTO_UPDATE=1      let the library and runtime guard download, once a day
#   ENDOFMODEL_REFRESH_HOURS=24   how often to look for new data
#   ENDOFMODEL_CACHE_DIR=...      where to save it (default ~/.cache/endofmodel)
#
# Docker or locked-down production: download at build time, then stay offline.
#   RUN pip install endofmodel && endofmodel update
#   ENV ENDOFMODEL_OFFLINE=1
