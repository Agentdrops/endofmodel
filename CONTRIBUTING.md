# Contributing to endofmodel

Thanks for helping! The registry is only as good as its data, so data fixes matter as much as code.

## Update or add a model (most common)

1. Open the provider's official deprecation page:
   - OpenAI: https://developers.openai.com/api/docs/deprecations
   - Anthropic: https://platform.claude.com/docs/en/about-claude/model-deprecations
   - Gemini API: https://ai.google.dev/gemini-api/docs/deprecations
2. Edit `src/endofmodel/data/<provider>.json`. Each entry looks like this:

   ```json
   {
     "ids": ["gpt-4o-2024-08-06", "gpt-4o-2024-11-20"],
     "deprecated_on": "2026-10-14",
     "retires_on": "2027-01-14",
     "replacement": "gpt-6-luna"
   }
   ```

   - `ids`: every model ID or alias that shares this schedule.
   - `retires_on`: the day calls stop working. Use `null` if not announced yet.
   - `redirects_to`: add **only** if the provider says requests are automatically routed to another model.
   - `notice_url` (optional): a link to the specific announcement, if it isn't the page in `source_url`.
3. Update `snapshot_date` at the top of the file.
4. Run `python scripts/build_registry.py`. It rebuilds `registry/v1/`, the copy that installed
   versions of endofmodel download, so users get your change as soon as it is merged, without
   a release.
5. Run `pytest`. The schema test catches typos and duplicate IDs, and a test fails if
   `registry/v1/` is out of date.
6. Open a PR and link the source in the description.

**Copy IDs and dates exactly from the official page.** Never use news articles or memory.

## The daily sync

The daily `sync-models.yml` workflow runs these scripts and opens one bot PR with the result:

- `scripts/sync_anthropic.py`: lifecycle dates and the active list in `anthropic.json`, from
  Anthropic's Models API (needs `ANTHROPIC_API_KEY`). It never deletes entries and keeps
  hand-added fields; add `replacement` for new entries during review.
- `scripts/sync_openrouter.py`: see below.
- `scripts/crosscheck.py`: compares the data with deprecations.info. Report only.
- `scripts/data_guard.py`: the safety rules. A missing model, an earlier retirement date, a shrinking provider, a removed file, or loss of more than 10% of an active list puts the PR on HOLD.
  Confirm each listed change on the official page before merging.

Each script takes `--input` (where it fetches) and `--report`, so you can run it locally on a
saved response.

## OpenRouter-synced providers

Files other than `openai.json`, `anthropic.json`, `gemini.json`, `bedrock.json` and
`vertex.json` are maintained by `scripts/sync_openrouter.py`. You can still
edit them by hand: the sync only adds entries and updates `retires_on`, and it keeps
`replacement`, `deprecated_on`, `redirects_to`, `notes` and `notice_url`. Filling in
`replacement` is the most useful review step on a sync PR. Run it locally with:

```bash
python scripts/sync_openrouter.py --dry-run
```

## Add a provider

Create `src/endofmodel/data/<provider>.json` with the same schema, add host and prefix mappings
in `registry.py` / `guard.py` if needed, and add tests.

## Development

```bash
git clone https://github.com/Agentdrops/endofmodel
cd endofmodel
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
pytest
ruff check .
```

Tests never call real APIs: they use `httpx.MockTransport`.

## Ground rules

- The core stays dependency-free. Optional features go behind extras (`endofmodel[guard]`).
- Hooks must never raise exceptions into the user's SDK call (warnings only).
- Be kind. We follow the [Contributor Covenant](https://www.contributor-covenant.org/version/2/1/code_of_conduct/).
