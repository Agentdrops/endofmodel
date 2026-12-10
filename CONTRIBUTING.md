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

## The weekly sync

The weekly `sync-models.yml` workflow (Mondays 06:00 UTC, or run it by hand from the Actions tab) runs these scripts and opens one bot PR with the result:

No API keys are needed.

- `scripts/sync_openrouter.py`: see below.
- `scripts/sync_pages.py`: reads the tables on each provider's official deprecation page
  (listed in `WRITE`) and updates the data files like the OpenRouter sync: a new model with a
  retirement date is added, a changed retirement date is updated, an empty `deprecated_on` or
  `replacement` is filled in. Nothing is deleted and hand-written fields stay. A model listed
  twice with different dates is left unchanged, and is reported unless our date is one of
  them (Bedrock's regional dates use the earliest instead). A page writes nothing and holds the PR when, once at least 5
  of its models are compared with ours, more than 20% disagree; when it would add 5 or more
  models but shares fewer than 5 with our data; or when it has no readable table left.
  Pages that also list current models
  (Vertex, Azure) add a model only once it retires within 120 days. Try it with
  `python scripts/sync_pages.py --dry-run`.
- `scripts/page_watch.py`: fetches every provider's official deprecation page (listed in
  `PAGES`) and reports model IDs and dates that appeared or disappeared since last week, marking
  IDs endofmodel has no entry for. The last snapshot is kept in `.github/page-watch.json`.
  Report only: read the page and update the data file. To watch a new page, add it to `PAGES`.
  A new model on Anthropic's models overview page goes in `anthropic.json`'s `active` list;
  bump its `snapshot_date` too, since the list only marks IDs unknown for 30 days after it.
- `scripts/crosscheck.py`: compares the data with deprecations.info, LiteLLM's model file and
  models.dev (models they list that we don't, dates that differ). Report only.
- `scripts/data_guard.py`: the safety rules. A missing model, an earlier retirement date, a shrinking provider, a removed file, or loss of more than 10% of an active list puts the PR on HOLD.
  Confirm each listed change on the official page before merging.

Each script takes `--report`, so you can run it locally. `sync_openrouter.py` and
`crosscheck.py` also take `--input` (and `crosscheck.py` `--litellm-input` and
`--modelsdev-input`) to read a saved response instead of fetching it. `scripts/sync_anthropic.py` (Anthropic's Models API) also exists for anyone with an
`ANTHROPIC_API_KEY`, but the weekly sync doesn't use it.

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

**How you find out about one.** The weekly bot PR includes a **New providers** section when
deprecations.info, LiteLLM or models.dev list deprecations for a provider endofmodel doesn't
track, the first week they do (`.github/providers-seen.json` remembers the rest). Not every
name is a real API provider (coding plans, resellers, regional copies): add the ones people
call directly.

**Checklist** (a test fails if step 2 is missing):

1. `src/endofmodel/data/<provider>.json` with the same schema, copied from the official
   deprecation page. `source_url` is that page.
2. That page in `PAGES` in `scripts/page_watch.py` (the `.md` copy if the site serves an up-to-date one; Google Cloud's Markdown copies lag the live pages, so its pages are read as HTML), so
   the weekly run watches it. If the provider has no page of its own, add it to
   `COVERED_ELSEWHERE` with the reason.
3. If the page has a table with a model column and a shutdown or retirement date column, add
   it to `WRITE` in `scripts/sync_pages.py` too, so new deprecations land in the bot PR on
   their own. Check first with `python scripts/sync_pages.py --dry-run`.
4. How users name it: the provider prefix in `_PROVIDER_ALIASES` (`registry.py`), the API
   host in `_HOST_PROVIDER` (`guard.py`), the framework label in `_FRAMEWORK_PROVIDERS`
   (`integrations/__init__.py`).
5. Its name in each cross-check source: `PROVIDERS`, `LITELLM_PROVIDERS` and
   `MODELSDEV_PROVIDERS` in `scripts/crosscheck.py`, and `RENAME` in
   `scripts/sync_openrouter.py` if OpenRouter's author prefix differs.
6. A row in the README's data sources table, and tests.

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
