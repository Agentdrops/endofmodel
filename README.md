# endofmodel

**Know before your LLM model dies.**

Providers retire LLM models all the time. When it happens, your app either fails with a
confusing `404 model_not_found`, or keeps "working" while the provider quietly answers with a
different model. `endofmodel` warns you **before** that happens and tells you what to switch to.

- ⚠️ **Warns on live calls** to deprecated models: retirement date, days left, replacement.
- 🔀 **Catches silent redirects**: the model that answered isn't the one you asked for.
- 🔍 **Blocks retired models in CI**, as PR annotations, SARIF, or a pre-commit hook.
- 📦 **Works offline**: the data ships inside the package. No API key, no network calls.

Covers **OpenAI, Anthropic, Gemini, OpenRouter**, plus Mistral, Z.ai, Moonshot and others via
OpenRouter. Works with the official SDKs, **LiteLLM** and **LangChain**.

## Install

```bash
pip install endofmodel               # check, scan, CLI (no dependencies)
pip install "endofmodel[guard]"      # + warnings on live OpenAI / Anthropic SDK calls
pip install "endofmodel[litellm]"    # + LiteLLM callback
pip install "endofmodel[langchain]"  # + LangChain callback
```

## Check a model

```console
$ endofmodel check gpt-4o-2024-05-13 claude-opus-4-5-20251101
gpt-4o-2024-05-13 (openai) was retired on 2026-10-23 and no longer works -> use gpt-5.6-sol
claude-opus-4-5-20251101 (anthropic) is deprecated and retires on 2027-01-22 (51 days left) -> use claude-opus-5-5
```

```python
import endofmodel

s = endofmodel.check("gpt-5-mini")
s.status, s.retires_on, s.days_left, s.replacement
# (<Status.DEPRECATED: 'deprecated'>, datetime.date(2026, 12, 11), 9, 'gpt-6.1-terra')
```

`endofmodel list --upcoming 30` shows everything retiring in the next 30 days.

## Warn on live API calls

Pass endofmodel's HTTP client to your SDK. Every call to a deprecated model then logs a
warning, once per model per process:

```python
from openai import OpenAI      # same for Anthropic(...); async_http_client() for async clients
import endofmodel

client = OpenAI(http_client=endofmodel.http_client())
client.chat.completions.create(model="gpt-5-mini", messages=[...])
# DeprecatedModelWarning: endofmodel: gpt-5-mini (openai) is deprecated and retires on
#   2026-12-11 (9 days left) -> use gpt-6.1-terra
```

It also warns when a **different model answers** than the one you requested. It only watches
traffic and never changes or blocks a request.

**LiteLLM and LangChain** make the HTTP calls for you, so use their callbacks instead:

```python
from endofmodel.integrations.litellm import install
install()                                            # every litellm.completion() call is checked

from endofmodel.integrations.langchain import EndOfModelCallbackHandler
llm = ChatOpenAI(model="gpt-5-mini", callbacks=[EndOfModelCallbackHandler()])
```

**OpenRouter** can retire a model on a different day than its author. Calls to
`openrouter.ai`, `provider="openrouter"`, or IDs like `openrouter/openai/gpt-5` use
OpenRouter's own dates.

## Alerts, errors and startup checks

```python
@endofmodel.on_event                       # send warnings where your team will see them
def alert(event):
    send_to_slack(event.message)

with endofmodel.translate_errors():        # a vague 404 becomes a clear ModelRetiredError
    client.chat.completions.create(model="gpt-4-0613", messages=[...])

endofmodel.assert_models_ok(               # refuse to start if a configured model is
    [os.environ["CHAT_MODEL"]],            # retired or retires within 14 days
    fail_under_days=14,
)
```

## CI gate

`endofmodel scan` finds model IDs in your code and fails (exit code 1) if any are retired or
retire within `--fail-under-days` (default 30). Mentions in docs (`.md`, `.txt`) are reported
but never fail the build.

```console
$ endofmodel scan src
✖ src/llm.py:12:15  gpt-4o-2024-05-13  retired 2026-10-23 -> gpt-5.6-sol
! src/summarize.py:8:20  gpt-5-mini  retires 2026-12-11 (9d) -> gpt-6.1-terra

2 finding(s): 1 retired, 1 critical
FAILED: retired models or models retiring within 30 days.
```

**GitHub Action**: findings appear as comments on the exact lines of the pull request:

```yaml
# .github/workflows/endofmodel.yml
on: [pull_request]
jobs:
  scan:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: Agentdrops/endofmodel@v0.3.1
```

Add `upload-sarif: true` (and `permissions: security-events: write`) to also get them as code
scanning alerts in the Security tab. All options are in [`action.yml`](action.yml).

**pre-commit**: stop a retired model before it's committed:

```yaml
# .pre-commit-config.yaml
repos:
  - repo: https://github.com/Agentdrops/endofmodel
    rev: v0.3.1
    hooks:
      - id: endofmodel
```

**Other CI**: `endofmodel scan . --format sarif -o endofmodel.sarif` writes
[SARIF](https://sarifweb.azurewebsites.net/), the standard format most code-review tools read.
`--format json` is also available.

## Where the data comes from

The registry is a set of JSON files in [`src/endofmodel/data/`](src/endofmodel/data), one per
provider:

- **OpenAI, Anthropic, Gemini**: copied by hand from the providers' official deprecation pages.
- **Everything else**: synced every week from OpenRouter's public model list. A bot opens a
  PR with the changes, and a human reviews it before merging.

New dates reach you when you upgrade the package. To use your own or fresher data, point
`ENDOFMODEL_REGISTRY_DIR` at a folder of JSON files in the same format.

> Dates can change. Confirm against the linked notice before migrating. Azure OpenAI, Amazon
> Bedrock and Vertex AI run their own schedules, which aren't covered yet.

## More

- [`examples/`](examples/): complete scripts for each feature
- [`CONTRIBUTING.md`](CONTRIBUTING.md): fixing a date or adding a model is a one-line JSON edit
- [`CHANGELOG.md`](CHANGELOG.md)

**Next up:** Azure OpenAI, Bedrock and Vertex AI schedules; automatic scraping of the
official deprecation pages; `endofmodel update` to fetch new data without upgrading.

## License

[Apache-2.0](LICENSE)
