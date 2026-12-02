# Changelog

## 0.2.0 (unreleased)

- LiteLLM callback (`endofmodel.integrations.litellm`): `install()`, or `handler` for the LiteLLM proxy. Warns before each call and flags silent redirects, for every provider LiteLLM routes to; OpenRouter routing gets OpenRouter's schedule. Extra: `endofmodel[litellm]`.
- LangChain callback handler (`endofmodel.integrations.langchain.EndOfModelCallbackHandler`): uses LangChain's standard `ls_model_name` / `ls_provider` metadata, sync and async; detects a `ChatOpenAI` pointed at OpenRouter. Extra: `endofmodel[langchain]`.
- Fix: a routing prefix (`openrouter/openai/gpt-5` requested, `openai/gpt-5` served) is no longer reported as a silent redirect.
- Examples `08_litellm.py` and `09_langchain.py`.

## 0.1.1 (unreleased)

- Fix: the runtime guard now works with current OpenAI (3.x) and Anthropic (2.x) SDKs, which use `httpx2`. `http_client()` / `async_http_client()` build an `httpx2` client when it is installed (Anthropic rejected plain `httpx` clients), and `wrap()` accepts clients from either library.
- `examples/`: seven usage scripts (check, startup check, OpenAI, Anthropic, OpenRouter, alerts and errors, scan), each with its install line, imports and expected output.
- Tests against the real OpenAI and Anthropic SDKs.

## 0.1.0 (tagged, not published)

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
