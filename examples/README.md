# Examples

How to use endofmodel in your own code. Each script starts with the `pip install` line
it needs, then the imports, and shows the output as comments under each call (notice URLs
shortened to `[...]`).

## The three-line version

```bash
pip install "endofmodel[guard]" openai
```

```python
import endofmodel
from openai import OpenAI

client = OpenAI(http_client=endofmodel.http_client())  # deprecated models now log a warning
```

The same `http_client=` works for `Anthropic(...)`, and for OpenRouter via
`OpenAI(base_url="https://openrouter.ai/api/v1", ...)`. For async clients
(`AsyncOpenAI`, `AsyncAnthropic`) use `endofmodel.async_http_client()`.

## Scripts

| Script | Shows | Install | Needs an API key |
|---|---|---|---|
| [`01_check_models.py`](01_check_models.py) | `check()`: status, retirement date, days left, replacement; what retires in the next 30 days | `pip install endofmodel` | no |
| [`02_startup_check.py`](02_startup_check.py) | `assert_models_ok()`: refuse to start when a configured model is retired or retires soon | `pip install endofmodel` | no |
| [`03_openai.py`](03_openai.py) | OpenAI SDK: `http_client()`, `wrap()`, `async_http_client()`, Chat Completions and Responses | `pip install "endofmodel[guard]" openai` | `OPENAI_API_KEY` |
| [`04_anthropic.py`](04_anthropic.py) | Anthropic SDK: `http_client()`, `wrap()`, `async_http_client()` | `pip install "endofmodel[guard]" anthropic` | `ANTHROPIC_API_KEY` |
| [`05_openrouter.py`](05_openrouter.py) | OpenRouter IDs (`anthropic/claude-opus-4.5`), LiteLLM `openrouter/...` IDs, guarding requests to openrouter.ai | `pip install "endofmodel[guard]" openai` | `OPENROUTER_API_KEY` |
| [`06_alerts_and_errors.py`](06_alerts_and_errors.py) | `on_event` callbacks for Slack/Sentry-style alerts; `translate_errors()` turning a vague 404 into `ModelRetiredError` | `pip install "endofmodel[guard]" openai` | `OPENAI_API_KEY` |
| [`07_scan_codebase.py`](07_scan_codebase.py) | `scan()`: find model IDs in code and config, and decide whether CI should fail | `pip install endofmodel` | no |
| [`08_litellm.py`](08_litellm.py) | LiteLLM callback: any provider LiteLLM supports, async, Router, OpenRouter routing, proxy config | `pip install "endofmodel[litellm]"` | `OPENAI_API_KEY` |
| [`09_langchain.py`](09_langchain.py) | LangChain callback handler: on a model, per call, across a chain, async; OpenRouter auto-detection | `pip install "endofmodel[langchain]" langchain-openai` | `OPENAI_API_KEY` |
| [`10_other_providers.py`](10_other_providers.py) | Any SDK built on httpx: OpenAI-compatible APIs via `base_url` (DeepSeek, Together, xAI...), `AzureOpenAI`, native Groq, Mistral and Cohere SDKs with `library="httpx"`; host prefixes and `provider=` | `pip install "endofmodel[guard]" openai` (plus `groq`, `mistralai`, `cohere` for the native SDK sections) | no (live parts need `DEEPSEEK_API_KEY`, `TOGETHER_API_KEY`, `AZURE_OPENAI_API_KEY`, `GROQ_API_KEY`, `MISTRAL_API_KEY`, `CO_API_KEY`) |
| [`11_cloud_platforms.py`](11_cloud_platforms.py) | Amazon Bedrock and Google Vertex AI IDs (inference profiles, ARNs, `@` versions, publisher paths) checked against each platform's own dates | `pip install endofmodel` | no |
| [`12_unknown_and_redirects.py`](12_unknown_and_redirects.py) | Typos and unknown models (`Status.UNKNOWN`), silent redirects (`Status.REDIRECTED`, `check_served_model()`), `warn_if_deprecated()` for clients not on httpx, `ModelNotFoundError` | `pip install endofmodel` | no (live part needs `OPENAI_API_KEY`) |
| [`13_data_and_config.py`](13_data_and_config.py) | `data_info()`, `refresh()`, your own entries with `ENDOFMODEL_REGISTRY_DIR` and `reload()`, offline and Docker settings | `pip install endofmodel` | no |

## CI setups

Copy-paste configs for the CI gate (see [`07_scan_codebase.py`](07_scan_codebase.py) for the
same check from Python):

| File | Use it for |
|---|---|
| [`ci/github-workflow.yml`](ci/github-workflow.yml) | GitHub Action: PR annotations on the exact lines, optional SARIF upload to code scanning |
| [`ci/pre-commit-config.yaml`](ci/pre-commit-config.yaml) | pre-commit hook: stop a retired model before it's committed |
| [`ci/other-ci.sh`](ci/other-ci.sh) | Any other CI: exit codes, SARIF and JSON output, `endofmodel: ignore` |

## Running them

```bash
python examples/01_check_models.py
OPENAI_API_KEY=sk-... python examples/03_openai.py
```

The output comments were captured on 2026-12-02 (examples 10 to 13 on 2026-12-14). The
exceptions are marked "Expected output": live calls in example 10 that were written from the
code because no API key was at hand. Dates, days left and model replies will
differ when you run them.
