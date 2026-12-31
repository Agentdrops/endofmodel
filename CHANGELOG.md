# Changelog

## 0.6.2 (2026-12-31)

Data release: no code changes to `check`, `scan`, the runtime guard, the GitHub Action or pre-commit hook. The package now bundles the data from every daily sync since 0.6.1 for library and runtime-guard users who don't set `ENDOFMODEL_AUTO_UPDATE=1`; they can also call `endofmodel.refresh()`.

- `claude-opus-5-6` and `claude-sonnet-5-6` are known: they were reported as unknown model IDs.
- **Dates corrected against official pages (2026-12-31).** Together moved 62 removals from 2026-12-18 to 2027-01-04 and scheduled `stable-diffusion-xl-base-1.0` for the same day. Added: Ant Ling's `ling-3.0-flash` and `ming-image-0.1-design`, Perplexity's `deepseek-v4.1-flash` and `gpt-image-2`, Nace's `drex-max-v1.2` and `drex-max-finance`, and first-generation `inkling` on Tinker. Azure no longer gives a date for `claude-sonnet-4-6` or `claude-opus-4-6`, so neither warns there.
- **inclusionAI, Recraft and Thinking Machines now follow their own pages**, not OpenRouter's dates: OpenRouter drops `ling-3.2-flash` on 2027-01-04, but Ant Ling still lists it as stable. (`lingsante-3.1-air-vl`, which Ant Ling's page doesn't mention, keeps OpenRouter's date.) Tinker still offers `inkling-small`, so it no longer shows as retired there. The page watch now covers Recraft and Thinking Machines.
- **Examples for every feature.** Four new runnable examples: other providers through the runtime guard (OpenAI-compatible APIs, Azure OpenAI, native Groq, Mistral and Cohere SDKs), Bedrock and Vertex AI IDs, unknown models and silent redirects, and data refresh with your own registry entries. `examples/ci/` has copy-paste configs for the GitHub Action, pre-commit and other CI systems.
- **Sync findings now reach a PR, for every provider** (maintainers). Findings the sync can't settle reached a PR only when some data had changed as well; otherwise they appeared only in the job summary. These include an official page listing several dates for one model, naming a model we don't have, or showing a new or removed date; an OpenRouter date a hand-curated file disagrees with; and a date deprecations.info, LiteLLM or models.dev disagrees with. They are now kept in `.github/state/needs-review.json`. A new one opens a PR marked REVIEW even when no data changed; that PR asks the maintainer for a review and doesn't merge itself. Merging it marks the findings as seen. HOLD PRs ask for a review too. Clean data changes still merge themselves.
- **Sync PR descriptions show sources.** A PR that changes data opens with a "Changes in this PR" table (old value, new value, and a link to the official page or OpenRouter page it came from). A PR with new findings has a "Needs your review" table, with endofmodel's date and the other source's date, each linked to its page. Fixes go in a separate PR to `main`: every sync rebuilds the bot's branch.

## 0.6.1 (2026-12-10)

- **Daily data sync that merges itself.** The sync now runs every day (06:00 UTC) instead of every Monday. When anything changed and the tests pass, its PR merges itself. The CLI, GitHub Action and pre-commit hook pick up the new data on their next run (they check at most once a day); the library and runtime guard only with `ENDOFMODEL_AUTO_UPDATE=1` or `endofmodel.refresh()`. It waits for a person in two cases: a draft marked **HOLD** when a safety rule trips (a model disappeared, a date moved earlier, a page's layout changed), and **REVIEW** when an official page shows a model ID endofmodel doesn't have yet (including on a page watched for the first time), which is added by hand (`python -m scripts.sources.watch --github-output` sets `review=true`).
- **The data audit reads two more date forms** (maintainers, `python -m scripts.checks.verify`): ordinal dates ("February, 28th, 2026") and changelog dates that leave the year out ("December 9th" under a "November 4, 2025" heading). A year-less date takes its year only from a date that opens its section, never from a date in a sentence. It now confirms eight more entries: Fish Audio's `speech-1.5` and `speech-1.6` and six Gemini shutdowns. The 48 entries it still can't confirm on its own (the page uses a display name such as "Command R", sunsets a whole API, or gives the date as a rule) were checked by hand against their pages: all are correct.
- `grok-voice-2.0`'s October 14, 2026 deprecation now cites xAI's own announcement (x.ai/news/grok-voice-3); the release notes give only the month.

## 0.6.0 (2026-12-10)

- **Maintainer tools reorganised** (no change for users): `scripts/` is now a package grouped by job, run as modules from the repo root: `scripts/sync/` (OpenRouter, official pages, Anthropic), `scripts/sources/` (page tables, page watch), `scripts/checks/` (safety rules, cross-checks, data audit), plus `scripts/common.py` for the shared paths and HTTP code. For example `python scripts/sync_pages.py --dry-run` is now `python -m scripts.sync.pages --dry-run`; `scripts/README.md` lists every command. The weekly sync's state files moved to `.github/state/`, and the tools' tests to `tests/maintainer/`.
- **Undated retirements are explained.** When a provider announces a retirement window but no exact day, the status now says so. For example: `kimi-k2.6 (moonshot) is deprecated, no exact retirement date yet: Moonshot plans to retire all K2 models by the end of December 2026 (closed to new users since 2026-10-31) -> use kimi-k3.1-pro`. The text comes from a new optional `retirement_note` field in the data. It appears in `ModelStatus.note`, `describe()`, warnings, the CLI and its JSON output (`"note"`), and scan results.
- **Retirements are per platform, OpenRouter included.** A model called through OpenRouter now only gets OpenRouter's own schedule, as Bedrock, Vertex AI and Azure already did. Before, a model with no OpenRouter date fell back to its author's date. OpenRouter often keeps serving a model through another host after the author retires it: `openai/gpt-5` stays on OpenRouter through Azure after OpenAI retires `gpt-5` on 2026-12-11, so it no longer warns through OpenRouter. Called directly, `gpt-5` still warns with OpenAI's date, and on Azure with Azure's date (2027-02-09).
- The OpenRouter sync checks the API's `expiration_date` against the per-endpoint dates on the model's OpenRouter page. OpenRouter's API sets `expiration_date` as soon as one provider endpoint has a date.
  - If any endpoint has no date, OpenRouter keeps serving the model, so no OpenRouter date is recorded. A date stored earlier is removed, and the model is listed in the bot PR. Examples: `openai/gpt-5`, `gpt-5-mini`, `gpt-5-nano`.
  - If every endpoint has a date, OpenRouter retires the model on the latest of them.
  - The model author's own file, when the sync writes one, still gets the API date. When a page can't be read, the API date is used as is.
- `liquid.json` now follows Liquid's deprecations page. Liquid still serves `d1.2-ultra` and recommends it as a replacement, so only OpenRouter's file has its 2026-12-11 date. Added: `d1-ultra`, `d1.1` and `d1` (deprecated, with Liquid's replacements).
- **Fix: the OpenRouter sync missed every model without text output.** OpenRouter's `/api/v1/models` lists only text-output models unless asked for `output_modalities=all`. The sync now asks for all of them (637 models, not 363), so image, audio and embedding models are no longer reported as unknown, and seven expiring models it missed are now tracked: Microsoft `mai-voice-2`, `mai-voice-2-flash` and `mai-transcribe-1.5`, plus three new providers, Fish Audio (`s1`), Liquid (`d1.2-ultra`) and Nace AI (`drex-v1.5`, `drex-v2.0`).
- **Third audit against official pages**, about 100 more models, each checked against the page it cites:
  - **AI21** sunset its whole Jamba API on 2026-08-09, so every Jamba model now shows as retired that day. Also adds `jamba-large-1.7` and `jamba-mini-2`.
  - **Gemini API**: 15 shut-down models from the changelog (Gemini 1.5, 2.0 experimental and thinking models, early 2.5 previews), and `gemini-3.1-flash-image` (deprecated).
  - **Vertex AI**: 26 image, video and preview endpoints from the release notes, plus Grok 4.1 on Vertex.
  - **Bedrock**: five models now in Legacy that end on 2027-04-25: Ministral 3 (3B, 8B, 14B), Kimi K2.5 and GLM 5.
  - **Moonshot**: 15 retired models (Kimi K2 previews, `kimi-k2.5`, `kimi-latest`, all `moonshot-v1` models), plus K2.6 and K2.7 Code (deprecated, retiring by end of December).
  - **Together AI**: 8 models from the changelog, and replacements for 11 entries.
  - **Fireworks**: 13 models.
  - **Upstage**: the `solar-pro3`, `solar-pro2`, `solar-mini` and `syn` aliases.
  - **OpenRouter**: `anthropic/claude-sonnet-4.5`, which OpenRouter serves until 2027-03-30, longer than Anthropic does, plus nine models no provider serves any more.
- Fix: four Fireworks models on Azure (`fw-glm-5`, `fw-glm-5.1`, `fw-glm-5.2`, `fw-inkling`) were removed. Azure still serves them on provisioned throughput.
- Fix: Mistral replacements now use the model IDs from Mistral's deprecations table (for example `mistral-small-2603`, `codestral-2508`), and 28 entries that had none now have one. Old Azure `gpt-35-turbo` versions now point to `gpt-35-turbo-0125`.
- **Fourth audit against official pages**:
  - Nace AI retired `drex-v1.5` (2026-11-08) and `drex-v2.0` (2026-11-24) earlier than OpenRouter's 2026-12-15 date, and answers them with `drex-max-v1.2`. Four more retired Drex models are added.
  - Fish Audio's `s1` and `transcribe-1` are served by `s3-pro` and `transcribe-2-pro` after 2026-12-31.
  - These two files and Upstage's now cite the vendor's own pages, so the OpenRouter sync no longer overwrites them. The page watch also covers the Fish Audio, Liquid and Nace AI deprecation pages (34 pages).
  - xAI's bare `grok-4`, `grok-4-fast` and `grok-4-1-fast` aliases retired on 2026-05-15, the same day as the dated IDs.
  - Replacements now match the cited pages: Vertex `gemini-3-pro-image-preview` → `gemini-3-pro-image`, Gemini `gemini-3.1-flash-image` → `gemini-nano-banana-3`, Moonshot entries → `kimi-k3` (or `kimi-k2.6` for the two older notices), `mai-image-2.5` → `mai-image-2.6`.
- **Fifth audit (every entry and URL rechecked against the live pages)**:
  - Every entry was rechecked against the page it cites (1,141 entries in 25 provider files): no retirement date differed from its page. The missing models below came from comparing each page with our data the other way round.
  - Mistral's `voxtral-mini-latest`, `voxtral-mini-realtime-latest`, `mistral-medium-latest`, `magistral-medium-latest`, `devstral-latest`, `devstral-medium-latest`, `magistral-small-latest`, `pixtral-large-latest`, `devstral-small-latest` and `mistral-saba-latest` aliases now share their model's schedule.
  - Vertex AI: `claude-haiku-4-5` retires 2027-02-28, `virtual-try-on-001` retires 2027-03-15, and `gemini-omni-flash-preview` is deprecated from 2026-11-06, from their model cards.
  - Upstage: 41 deprecated document, OCR and extraction model versions. Six have retirement dates: `document-parse-260128` and `ocr-250904` (2026-10-12), `document-parse-260630` and `ocr-260630` (2026-11-02), `information-extract-260904` and `document-classify-260904` (2026-12-14).
  - Fish Audio: `s2.1-pro-free` is replaced by `s3-pro-free`; `speech-1.5` and `speech-1.6` are deprecated from 2026-02-28, with no retirement date given.
  - Perplexity: the Agent API's own retirement dates for `anthropic/claude-opus-4-5` and `anthropic/claude-sonnet-4-5` (2027-01-22), `openai/gpt-5`, `openai/gpt-5-mini` and `openai/gpt-5-nano` (2026-12-11), `google/gemini-2.5-flash` (2026-03-20), `google/gemini-2.5-pro` and `google/gemini-3-pro-preview` (2026-04-01), reachable with provider `"perplexity"`. The model authors' and OpenRouter's dates are unchanged.
  - Groq's `deepseek-r1-distill-llama-70b-specdec` entry now explains the conflicting March 24 and April 14 shutdown dates on its page; the earlier date is used.
- Fix (maintainers): `python -m scripts.sync.anthropic` looked for its data file in the wrong folder after the reorganisation. A new test checks that every tool's default paths exist.
- **Vertex AI pages are read as HTML**: Google Cloud's Markdown copies lagged the live pages by days (in December 2026 one still showed Claude Sonnet 4.5 shutting down on November 30 after Google moved it to December 8). The page sync now reads its two Vertex pages (model versions and open models) as HTML, the page watch reads all three (those two and the partner-models page) as HTML, and the audit (`scripts/checks/verify.py`) rechecks on the HTML any entry a Markdown copy doesn't confirm.
- The page watch ignores a page's "Last updated" date and its site navigation, so neither reports a page as changed on its own.
- The audit no longer lets a model card's release date veto the section that holds its retirement dates (Vertex AI's AI21 Jamba models).
- **`codestral-latest` retires on December 31, 2026**: Mistral's models page lists the alias alongside `codestral-2508`, retiring that day, and names no replacement. The page sync skips `*-latest` aliases because they usually move to a newer model, so this one was added by hand; `check` and `scan` now warn about it.
- Together AI's Mistral-7B-Instruct-v0.3 redirect cites the changelog entry that dates it (January 29, 2026).

## 0.5.1 (2026-12-10)

- **Official page sync, no API keys**: every week the sync reads the deprecation tables on 13 official pages (OpenAI, Anthropic, Gemini, Vertex AI, Bedrock, Azure, Mistral, Groq, Together AI, Cohere, AI21) and writes new deprecated models and changed retirement dates into the bot PR, like the OpenRouter sync (`scripts/sync_pages.py`). A page that disagrees with most of the existing data writes nothing and holds the PR.
- **Official page watch**: every week the sync reads each provider's official deprecation page (31 pages, see below) and reports model IDs and dates that appeared or disappeared, marking IDs endofmodel doesn't have yet (`scripts/page_watch.py`).
- **Every provider watched**: Z.ai, Moonshot (Kimi), Upstage and inclusionAI (Ant Ling) now have their official pages watched too (31 pages in all); Microsoft's models are covered by the Azure pages. A test fails if a provider's data file has no watched page.
- **New providers called out**: the bot PR includes a "New providers" section when a cross-check source lists deprecations for a provider endofmodel doesn't track yet, the first week it does. CONTRIBUTING has the checklist for adding one.
- **More cross-checks**: besides deprecations.info, the sync compares the data with LiteLLM's model file (over a thousand deprecation dates with source links) and models.dev. Report only.
- **37 more retired and deprecated models**, each checked against the provider's official page: Vertex AI open models (16) from Google's deprecation table, Alibaba Model Studio (13 of its own models, with the replacements its retirement notices recommend), Ant Ling (7: Ling-1T, Ring-1T, Ling-2.5-1T, Ring-2.5-1T, Ling-2.6-1T, Ring-2.6-1T and Ling-2.6-flash) and Perplexity (`r1-1776`). Third-party models a host merely stops serving (`glm-4.7` on Alibaba, `llama-3-8b-instruct` on Perplexity) are left out, so a bare ID isn't reported retired for everyone.
- The page sync skips fine-tuning sections (a "Fine-tuning" or "Training" heading and what is under it): their tables date when a model stops being a fine-tuning base, not when it stops serving requests. Together's "Deprecation history > Fine-tuning" table was being read as retirements.
- A model ID served by several hosts with different schedules is now reported **retired** once every host has shut it down (since the last of those days), instead of no answer: `meta-llama/llama-guard-4-12b` is retired since 2026-08-25.
- **Data audit against official pages** (`scripts/verify_data.py`, maintainers): fetches the page each entry cites and checks that the model ID and its dates sit in the same table row or dated notice; OpenRouter entries are checked against OpenRouter's model list. All 961 entries were checked.
- Fix: `mistralai/mistral-medium-3-5` (OpenRouter) retires 2027-04-30, as on Mistral's page and OpenRouter's model page, not 2027-01-31. `moonshotai/kimi-k2-0905` has been unavailable on OpenRouter since 2026-12-02 and now shows as retired that day, not 2026-12-31.
- **Second audit against official pages** (all 22 providers): 34 more models (Upstage's older Solar versions and embeddings, six Fireworks models on Azure, `claude-mythos-preview`, Jamba Instruct and Command R/R+ on Azure, `gemini-3.5-flash` and `gemini-3.7-flash` now routed to newer models, two retired Gemini agents, `grok-voice-2.0`, Together's `mistral-7b-instruct-v0.3` redirect). Fix: `claude-sonnet-4-5` on Vertex AI retired 2026-12-08, not 2026-11-30. 26 missing or stale replacements filled in (Gemini Live and image models, old Azure OpenAI versions, Together, OpenRouter), redirects added where providers route requests (`solar-mini4`, `qwen3.8-max-preview`, xAI image and transcription slugs), and aliases the pages name (`claude-opus-4-5`, `claude-sonnet-4-5`, `command-r`, `command-r-plus`, `solar-mini-4`, Qwen `-latest` names). Mistral's page is read from docs.mistral.ai/models.
- xAI's pages are now read from docs.grok.com (docs.x.ai redirects there).
- The weekly sync no longer calls Anthropic's Models API, so no `ANTHROPIC_API_KEY` is needed. Anthropic's list of active models is now updated by hand from the models overview page (which the page watch reports on), and is trusted for 30 days: after that, a Claude ID missing from it is no longer reported as unknown, so a model released since never gets a false warning.
- The data sync runs weekly (Mondays 06:00 UTC) instead of daily. endofmodel now trusts OpenRouter's model list for 14 days instead of 7, so the unknown-model check stays on between weekly updates.

## 0.5.0 (2026-12-10)

- **Gemini on Vertex AI**: Google's own retirement dates for Gemini, Imagen, Veo, embedding and PaLM models on Vertex (from Google's model versions page) are in the `vertex` data. `vertex_ai/gemini-2.5-pro` now retires 2026-10-20 (Vertex), while `gemini-2.5-pro` keeps the Gemini API's 2026-12-01. This restores the Gemini-on-Vertex warnings that 0.4.0 turned into unknown.
- **New providers**, from each provider's own deprecation page: Microsoft Foundry / Azure OpenAI (343 model IDs, as a platform with its own dates: `azure/gpt-4o-2024-05-13` runs until 2027-01-14 on Azure though OpenAI retired it on 2026-10-23), Groq, Fireworks AI, Together AI, Cohere, xAI, DeepSeek, Perplexity, AI21 and Alibaba Model Studio (Qwen, Wan). Mistral now comes from Mistral's own page instead of OpenRouter. The runtime guard knows their API hosts, and Azure deployment URLs.
- **37 older OpenAI models** (davinci, curie, text-davinci-003, gpt-3.5-turbo-0301, gpt-4-vision-preview and more) and **6 Gemini models** (gemini-4-argon, lyria-realtime-exp and preview Imagen and Veo models), found by the cross-check and confirmed on the official pages.
- **Live-call warnings for every provider**: the guard already worked with any httpx-based SDK; it now knows each new provider's API host, so calls are checked against that provider's dates. LiteLLM (`ai21_chat`) and LangChain (`azure_openai`, Azure endpoints) labels map to the right provider. New `http_client(library="httpx")` for SDKs that reject httpx2 clients (Groq, Cohere, Mistral; tested with their real SDKs). The README shows how to plug it into each SDK.
- **Every OpenRouter model**: the sync now records OpenRouter's full model list, so a model ID OpenRouter doesn't serve shows as unknown (only while the list is under 7 days old). Models that vanish from it without an existing retirement entry are recorded as retired that day.
- `scan` no longer reports single-word model IDs (Cohere's `command`, OpenAI's `ada`) found in free text; `check` still knows them. A deprecated model with no retirement date shows as "deprecated, no retirement date yet".
- Fix: with `ENDOFMODEL_AUTO_UPDATE=1`, the first async call no longer blocks the event loop while fresh data downloads (up to a few seconds); the download runs in a thread.
- Fix: the OpenRouter sync no longer rewrites hand-curated data files (it re-sorted the Bedrock and Vertex files).
- **Daily data sync** (maintainers): the sync workflow now runs every day, and also syncs Anthropic's lifecycle dates and active models from the Models API (`scripts/sync_anthropic.py`).
- **Cross-check** with deprecations.info on every sync (`scripts/crosscheck.py`): models it lists that the data lacks, and dates that differ, appear in the sync PR. It never writes data.
- **Safety rules** for automatic updates (`scripts/data_guard.py`): a sync where a model disappeared, a retirement date moved earlier, a provider lost entries, a model list dropped by more than 10% or a data file was removed opens as a draft PR marked HOLD.

## 0.4.1 (2026-12-10)

- README: removed the maintainer release steps, so they no longer show on PyPI. No code or data changes.
- Changelog: the Amazon Bedrock and Vertex AI notes now sit under 0.4.0, the release they shipped in.

## 0.4.0 (2026-12-09)

- **Amazon Bedrock model IDs**, with Bedrock's own retirement schedule. New `bedrock` data from AWS's Bedrock model lifecycle page: 52 models across Anthropic, Amazon, AI21, Cohere, DeepSeek, Google Gemma, Meta, MiniMax, Mistral, Moonshot, NVIDIA, Qwen, TwelveLabs, Writer and Z.ai. Recognised in every form: base IDs, context-window variants (`:200k`), cross-region inference profile prefixes (`us.`, `us-gov.`, `ca.`, `eu.`, `apac.`, `jp.`, `au.`, `in.`, `global.`), foundation-model and inference-profile ARNs, and LiteLLM `bedrock/...` routes. Bedrock's dates win over the author's (Claude Sonnet 4.5: Anthropic 2026-11-30, Bedrock 2027-04-08); Bedrock publishes no replacements, so the author's is shown. A Bedrock ID with no Bedrock record is active if the author lists the model as active, and **unknown** (with the reason) if the author has deprecated or retired it, or doesn't list it at all: Anthropic's dates never fail a Bedrock build on their own.
- **Vertex AI model IDs**, with Google's own retirement schedule. New `vertex` data from Google's partner model deprecations page (Claude 3 to 4.5, Jamba 1.5). `claude-sonnet-4-5@20250929`, `...@latest`/`@default`, `projects/.../publishers/anthropic/models/...` and `vertex_ai/...` are checked the same way as Bedrock IDs: Google's dates win (Claude 3 Haiku: Anthropic 2026-04-20, Vertex 2026-08-23), and a model the author retired with no Vertex record (Claude Opus 4.1, which Google still serves) is **unknown**, not retired. Plain IDs always mean the author's API: Vertex data is never used for them. **Behaviour change:** `vertex_ai/gemini-...` IDs no longer take the Gemini API's dates; one the Gemini API has retired is now unknown until Gemini-on-Vertex dates are added.
- `scan` finds Bedrock and Vertex IDs in code and config; the runtime guard reads the model from Bedrock (`/model/{id}/invoke`, `converse`, streaming variants; commercial, GovCloud, FIPS, dual-stack and China hosts; the model in the body on the OpenAI-compatible and `bedrock-mantle` paths) and Vertex (`publishers/.../models/...:rawPredict`, any regional or multi-region host) request URLs, and doesn't mistake a platform answering with the author's ID for a redirect. `claude.googleapis.com` (Claude on Google Cloud, Anthropic managed) uses Anthropic's dates.
- LiteLLM's `bedrock/mantle/`, `bedrock/openai/`, `bedrock/async_invoke/` routes and the `bedrock_mantle/` prefix are recognised.
- `ModelStatus.note`: the reason behind an unknown status, when there is more to say.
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
