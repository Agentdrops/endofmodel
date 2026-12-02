# Changelog

## 0.1.0 (unreleased)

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
