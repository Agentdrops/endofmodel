# Changelog

## 0.4.0 (2026-12-09)

- **New deprecation data without a new release.** The registry is now also published at a fixed URL (`registry/v1/` on the `main` branch), rebuilt with every merged data change. endofmodel downloads it, saves a copy, and uses it in place of the data bundled in the package. Upgrading to 0.4.0 is the last upgrade needed just to get new dates.
  - CLI (`check`, `scan`, `list`) and so the GitHub Action and pre-commit hook: checks for new data at most once every 24 hours (`ENDOFMODEL_REFRESH_HOURS`). `--offline` or `ENDOFMODEL_OFFLINE=1` turns this off.
  - Library and runtime guard: no network calls unless you opt in with `ENDOFMODEL_AUTO_UPDATE=1`, or call `endofmodel.refresh()`.
  - `endofmodel update` downloads the latest data now.
  - Never breaks: a 2-second timeout, and on any failure (offline, firewall, bad file, checksum mismatch) it uses the last saved copy, then the bundled data.
  - The copy is saved in `ENDOFMODEL_CACHE_DIR`, else `~/.cache/endofmodel` (`%LOCALAPPDATA%\endofmodel` on Windows), else the temp folder, else kept in memory. The installed package is never modified.
  - Bundled data is used when it is newer than the downloaded copy (for example right after upgrading).
  - `endofmodel --version` shows the data version and where it came from; `endofmodel.data_info()` returns the same. The CLI warns when the data in use is more than 30 days old.
  - Maintainers: `scripts/build_registry.py` writes `registry/v1/`; a test fails if it is out of date. The weekly OpenRouter sync rebuilds it.

- `endofmodel scan` reports fewer false positives. In source code (Python, JS/TS, Go, Ruby, Java, Kotlin, Rust, C#, PHP, notebooks), a model ID only counts inside quotes, so a variable named `o1` or a comment mentioning an old model no longer fails the build. Config files (`.json`, `.yaml`, `.toml`, `.ini`, `.cfg`, `.env`), shell scripts and docs are scanned as before.
- `# endofmodel: ignore` (any comment style, any case) on a line silences findings on that line.
- Anthropic data: added the older Claude models from the deprecation history on Anthropic's model deprecations page. These are Claude 3.5 Sonnet (`20240620`, `20241022`), Claude 3 Opus, Claude 3 Sonnet, Claude 2.0 and 2.1, and Claude 1.x and Instant 1.x. All are retired, and each has Anthropic's recommended replacement.
- New `Status.UNKNOWN`. For Anthropic, endofmodel now also keeps the list of active models, from the "Model status" table on Anthropic's deprecations page. A Claude ID that is on neither the active nor the deprecated list, such as a typo like `claude-sonet-5-5` or a retired model missing from the data, is reported as unknown instead of active. `check()` returns it, `scan` shows it as `?` (a warning that never fails the build; SARIF rule `unknown-model`), and the runtime guard emits `UnknownModelWarning`. `assert_models_ok()` does not raise for it. Registry files can declare this with the new optional `id_pattern` and `active` fields.
- "Model not found" from the provider for a model endofmodel has no retirement record for: the runtime guard emits `ModelNotFoundWarning` (event kind `not_found`), and `translate_errors()` raises the new `ModelNotFoundError`. Both suggest checking for a typo and link to the form for reporting a retired model.
- `translate_errors()` now also recognises errors that carry the status code only on their `response` (for example `httpx.HTTPStatusError`).

## 0.3.2 (2026-12-03)

- README rewritten as a usage guide: quickstart, a section per feature, GitHub Action inputs and outputs, CLI and Python API reference, FAQ, and images (banner, how-it-works diagram, terminal screenshots from real output). Links and images are absolute, so they also show on PyPI.
- `scripts/readme/render_images.py` regenerates the terminal screenshots.
- No code changes.

## 0.3.1 (2026-12-02)

- GitHub Action: shorter `description` (under 125 characters) so the action can be listed on the GitHub Marketplace. No code changes.

## 0.3.0 (2026-12-02)

- GitHub Action (`uses: Agentdrops/endofmodel@v0.3.0`): annotates the exact lines in pull requests, writes a job summary, and can upload SARIF to code scanning (`upload-sarif: true`). Outputs `failed`, `findings`, `sarif-file`.
- pre-commit hook (`id: endofmodel`): scans staged files.
- `endofmodel scan`: `--format sarif` (SARIF 2.1.0, validated against the official schema) and `--format github` (workflow annotations), `-o/--output FILE`, several paths at once. Paths are reported relative to the current directory (`scan src` reports `src/app.py`).
- `endofmodel.scan.fails()`: whether a single finding fails the gate.

## 0.2.0 (2026-12-02)

- LiteLLM callback (`endofmodel.integrations.litellm`): `install()`, or `handler` for the LiteLLM proxy. Warns before each call and flags silent redirects, for every provider LiteLLM routes to; OpenRouter routing gets OpenRouter's schedule. Extra: `endofmodel[litellm]`.
- LangChain callback handler (`endofmodel.integrations.langchain.EndOfModelCallbackHandler`): uses LangChain's standard `ls_model_name` / `ls_provider` metadata, sync and async; detects a `ChatOpenAI` pointed at OpenRouter. Extra: `endofmodel[langchain]`.
- Fix: a routing prefix (`openrouter/openai/gpt-5` requested, `openai/gpt-5` served) is no longer reported as a silent redirect.
- Examples `08_litellm.py` and `09_langchain.py`.

## 0.1.1 (2026-12-02)

- Fix: the runtime guard now works with current OpenAI (3.x) and Anthropic (2.x) SDKs, which use `httpx2`. `http_client()` / `async_http_client()` build an `httpx2` client when it is installed (Anthropic rejected plain `httpx` clients), and `wrap()` accepts clients from either library.
- `examples/`: seven usage scripts (check, startup check, OpenAI, Anthropic, OpenRouter, alerts and errors, scan), each with its install line, imports and expected output.
- Tests against the real OpenAI and Anthropic SDKs.

## 0.1.0 (2026-12-02)

First release.

- Bundled registry for OpenAI (89 entries), Anthropic (9) and Gemini API (50), snapshot 2026-12-02.
- `check()`, `assert_models_ok()`.
- Runtime guard for httpx-based SDKs: `http_client()`, `async_http_client()`, `wrap()`.
- Silent-redirect detection (`ModelRedirectedWarning`).
- `translate_errors()` → `ModelRetiredError`.
- `on_event()` callbacks for custom alerting.
- `endofmodel check | scan | list` CLI with `--json` and a CI gate (`--fail-under-days`).
- Weekly OpenRouter sync (`scripts/sync_openrouter.py`, `sync-models.yml`) that opens registry PRs; adds Microsoft, Mistral, Moonshot, Upstage and Z.ai.
- OpenRouter schedule (`openrouter.json`): used for requests to `openrouter.ai`, `provider="openrouter"` and `openrouter/...` model IDs.
