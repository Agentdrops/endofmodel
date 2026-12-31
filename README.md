<p align="center">
  <img src="https://raw.githubusercontent.com/Agentdrops/endofmodel/main/docs/assets/banner.svg" alt="endofmodel: know before your LLM model dies" width="100%">
</p>

<p align="center">
  <a href="https://pypi.org/project/endofmodel/"><img src="https://img.shields.io/pypi/v/endofmodel.svg" alt="PyPI"></a>
  <a href="https://pypi.org/project/endofmodel/"><img src="https://img.shields.io/pypi/pyversions/endofmodel.svg" alt="Python versions"></a>
  <a href="https://github.com/Agentdrops/endofmodel/actions/workflows/ci.yml"><img src="https://github.com/Agentdrops/endofmodel/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <a href="https://github.com/marketplace/actions/endofmodel-scan"><img src="https://img.shields.io/badge/Marketplace-endofmodel%20scan-blue?logo=github" alt="GitHub Marketplace"></a>
  <a href="https://github.com/Agentdrops/endofmodel/blob/main/LICENSE"><img src="https://img.shields.io/pypi/l/endofmodel.svg" alt="License"></a>
</p>

<p align="center">
  <a href="#quickstart"><b>Quickstart</b></a> ·
  <a href="#usage-guide"><b>Usage guide</b></a> ·
  <a href="#ci-gate"><b>CI gate</b></a> ·
  <a href="https://github.com/Agentdrops/endofmodel/tree/main/examples"><b>Examples</b></a> ·
  <a href="https://github.com/Agentdrops/endofmodel/blob/main/CHANGELOG.md"><b>Changelog</b></a>
</p>

Providers retire LLM models all the time. When it happens, your app either fails with a
confusing `404 model_not_found`, or keeps "working" while the provider quietly answers with a
different model. **endofmodel** warns you *before* that happens and tells you what to switch to.

- ⚠️ **Warns on live calls** to deprecated models: retirement date, days left, replacement.
- 🔀 **Catches silent redirects**: the model that answered isn't the one you asked for.
- 🔍 **Blocks retired models in CI**: PR annotations, SARIF, or a pre-commit hook.
- 📦 **Works offline**: the data ships inside the package. No API key, no network calls.
- 🧩 **Fits your stack**: any SDK built on httpx (OpenAI, Anthropic, Azure OpenAI, Groq, Mistral, Cohere, Together, and any OpenAI-compatible API), **LiteLLM**, **LangChain**, **OpenRouter**.

<p align="center">
  <img src="https://raw.githubusercontent.com/Agentdrops/endofmodel/main/docs/assets/how-it-works.svg" alt="endofmodel catches old model IDs at four points: on commit, in pull requests, at startup and on every live API call, all from one built-in registry" width="100%">
</p>

## Contents

- [Quickstart](#quickstart)
- [Usage guide](#usage-guide)
  1. [Check a model](#1-check-a-model)
  2. [Warn on live API calls](#2-warn-on-live-api-calls) (OpenAI, Anthropic, LiteLLM, LangChain, OpenRouter)
  3. [Refuse to start with a dying model](#3-refuse-to-start-with-a-dying-model)
  4. [Send alerts and get clear errors](#4-send-alerts-and-get-clear-errors)
  5. [CI gate](#ci-gate) (CLI, GitHub Action, pre-commit, other CI)
- [Reference](#reference)
- [Where the data comes from](#where-the-data-comes-from)
- [FAQ](#faq)

## Quickstart

```bash
pip install endofmodel
```

Ask about any model ID:

```bash
endofmodel check gpt-4o-2024-05-13
```

Find every outdated model ID in your project (exit code 1 if something must change):

```bash
endofmodel scan .
```

Get a warning on every live call to a deprecated model:

```python
from openai import OpenAI
import endofmodel

client = OpenAI(http_client=endofmodel.http_client())  # pip install "endofmodel[guard]"
```

That's the whole setup. The rest of this page goes through each feature in detail.

## Usage guide

### Install

| Command | What you get |
|---|---|
| `pip install endofmodel` | `check`, `scan`, startup checks, CLI. **No dependencies.** |
| `pip install "endofmodel[guard]"` | + warnings on live SDK calls (any SDK built on httpx) |
| `pip install "endofmodel[litellm]"` | + LiteLLM callback |
| `pip install "endofmodel[langchain]"` | + LangChain callback |

Python 3.10 or newer.

### 1. Check a model

**From the terminal:**

<img src="https://raw.githubusercontent.com/Agentdrops/endofmodel/main/docs/assets/demo-check.svg" alt="endofmodel check output: gpt-4o-2024-05-13 is retired, use gpt-5.6-sol; claude-opus-4-5-20251101 is deprecated and retires 2027-01-22, use claude-opus-5-5; gpt-6-luna has no deprecation announced" width="100%">

```bash
endofmodel check gpt-5-mini claude-opus-4-5     # several at once; aliases work
endofmodel check openai/gpt-4o-2024-05-13 --provider openrouter
endofmodel list --upcoming 30                    # everything retiring in the next 30 days
endofmodel list --provider anthropic --json      # machine-readable
```

**From Python:**

```python
import endofmodel

s = endofmodel.check("gpt-5-mini")
s.status  # Status.DEPRECATED  (also ACTIVE, RETIRED, REDIRECTED, UNKNOWN)
s.retires_on  # datetime.date(2026, 12, 11)
s.days_left  # 8
s.replacement  # 'gpt-6.1-terra'
s.notice_url  # the provider's official deprecation notice
s.describe()  # one human-readable sentence, as printed by the CLI
```

For Anthropic, endofmodel also keeps the list of **active** models, so a Claude ID on neither
list comes back as `UNKNOWN` instead of looking healthy:

```python
endofmodel.check("claude-sonet-5-5").status  # Status.UNKNOWN: a typo, or missing from our data
```

Other models that aren't in the registry come back as `ACTIVE`: nothing has been announced for
them.

### 2. Warn on live API calls

endofmodel only **watches** traffic. It never changes, delays or blocks a request. Each warning
is logged once per model per process.

<img src="https://raw.githubusercontent.com/Agentdrops/endofmodel/main/docs/assets/demo-guard.svg" alt="Warnings printed by an app using endofmodel: gpt-5-mini is deprecated and retires on 2026-12-11, use gpt-6.1-terra; requested gpt-4o but the provider answered with gpt-6.1-terra" width="100%">

**OpenAI and Anthropic SDKs.** Pass endofmodel's HTTP client when you create the client:

```python
from openai import OpenAI, AsyncOpenAI
from anthropic import Anthropic
import endofmodel

client = OpenAI(http_client=endofmodel.http_client())
client = Anthropic(http_client=endofmodel.http_client())
client = AsyncOpenAI(http_client=endofmodel.async_http_client())  # async clients

client = endofmodel.wrap(OpenAI())  # or attach to a client that already exists
```

**Every other provider.** The guard hooks into httpx, not into one SDK, so it works with any SDK
built on httpx. It reads the model from the request and the provider from the API host, so each
call is checked against that provider's own dates:

```python
# OpenAI-compatible APIs: xAI, DeepSeek, Groq, Together, Fireworks, Perplexity, Mistral, Qwen...
client = OpenAI(base_url="https://api.x.ai/v1", http_client=endofmodel.http_client())
client = OpenAI(base_url="https://api.deepseek.com", http_client=endofmodel.http_client())

# Azure OpenAI / Microsoft Foundry: the deployment name is checked against Azure's own dates
client = AzureOpenAI(
    azure_endpoint="https://myres.openai.azure.com",
    api_version="2024-10-21",
    http_client=endofmodel.http_client(),
)

# Native SDKs built on plain httpx: ask for an httpx client
client = Groq(http_client=endofmodel.http_client(library="httpx"))
client = cohere.ClientV2(httpx_client=endofmodel.http_client(library="httpx"))
client = Mistral(client=endofmodel.http_client(library="httpx"))  # from mistralai.client
client = endofmodel.wrap(Groq())  # or attach to a client that already exists
```

Hosts it knows: OpenAI, Anthropic, Gemini, Vertex AI, Bedrock, Azure, OpenRouter, Mistral, Groq,
Fireworks, Together, Cohere, xAI, DeepSeek, Perplexity, Alibaba (DashScope) and AI21. Calls to other
hosts are still checked by model ID.

You get three kinds of warning:

| Warning | When |
|---|---|
| `DeprecatedModelWarning` | You call a model that has a retirement date. |
| `RetiredModelWarning` | You call a model whose retirement date has passed. |
| `ModelRedirectedWarning` | The response came from a **different model** than the one you asked for. |

**LiteLLM.** LiteLLM makes the HTTP calls itself, so register the callback instead:

```python
from endofmodel.integrations.litellm import install

install()  # every litellm.completion() / acompletion() / Router call is now checked
```

It covers every provider LiteLLM supports: `groq/...`, `azure/...`, `xai/...`,
`together_ai/...` and so on are checked against that provider's own dates.

**LangChain.** Add the callback handler to a model, a single call, or a whole chain:

```python
from langchain_openai import ChatOpenAI
from endofmodel.integrations.langchain import EndOfModelCallbackHandler

llm = ChatOpenAI(model="gpt-5-mini", callbacks=[EndOfModelCallbackHandler()])
chain.invoke(inputs, config={"callbacks": [EndOfModelCallbackHandler()]})
```

It works with any LangChain chat model (`ChatGroq`, `ChatMistralAI`, `AzureChatOpenAI`,
`ChatXAI`...): the provider comes from the model's own metadata.

**OpenRouter.** OpenRouter can retire a model on a different day than its author, so it has its
own data. It's used automatically for calls to `openrouter.ai`, for `provider="openrouter"`, and
for LiteLLM-style IDs like `openrouter/openai/gpt-5`. Like every platform, only its own schedule
counts: OpenRouter keeps serving `openai/gpt-5` through Azure after OpenAI retires `gpt-5`, so it
warns when called directly but not through OpenRouter.

```python
client = OpenAI(base_url="https://openrouter.ai/api/v1", http_client=endofmodel.http_client())
```

### 3. Refuse to start with a dying model

Check the models in your config when the app boots, so a deploy fails loudly instead of
production failing quietly:

```python
import os
import endofmodel

endofmodel.assert_models_ok(
    [os.environ["CHAT_MODEL"], os.environ["SUMMARY_MODEL"]],
    fail_under_days=14,  # also fail if a model retires within 14 days
)
# raises ModelExpiringError listing each problem and its replacement
```

### 4. Send alerts and get clear errors

**Alerts.** Send every warning where your team will see it (Slack, Sentry, metrics...):

```python
@endofmodel.on_event
def alert(event):  # "deprecated" | "retired" | "redirected" | "unknown" | "not_found"
    send_to_slack(event.message)
```

**Clear errors.** A retired model usually fails with a vague `404`. Turn it into an error that
says what happened and what to use instead:

```python
with endofmodel.translate_errors():
    client.chat.completions.create(model="gpt-4-0613", messages=[...])
# ModelRetiredError: gpt-4-0613 (openai) was retired on ... -> use gpt-5.6-sol
```

**Models endofmodel doesn't know about.** If the provider answers "model not found" for a model
with no retirement record, the runtime guard warns (`ModelNotFoundWarning`) and
`translate_errors()` raises `ModelNotFoundError`. Both say to check for a typo and link to a
form for reporting the model as retired, so it can be added to the data.

## CI gate

`endofmodel scan` finds model IDs in your code and config, and exits with code **1** if any are
retired or retire within `--fail-under-days` (default **30**).

<img src="https://raw.githubusercontent.com/Agentdrops/endofmodel/main/docs/assets/demo-scan.svg" alt="endofmodel scan output: app.py line 2 uses retired gpt-4o-2024-05-13; app.py line 3 uses claude-opus-4-5-20251101, retiring 2027-01-22; NOTES.md mentions gpt-4o-2024-05-13 in docs; scan failed with exit code 1" width="100%">

| Mark | Meaning | Fails the build? |
|---|---|---|
| `✖` | Retired, or retires within `--fail-under-days` | yes |
| `~` | Deprecated, retires later | no |
| `?` | Unknown: looks like a Claude model but is on none of Anthropic's lists (typo, or missing from our data) | no |
| `·` | Mentioned in docs (`.md`, `.txt`) | never |

It scans Python, JS/TS, Go, Ruby, Java, Kotlin, Rust, C#, PHP, shell, notebooks, and config
files (`.json`, `.yaml`, `.toml`, `.ini`, `.cfg`, `.env`), and skips `.git`, `node_modules`
and virtualenvs.

In source code, only model IDs inside quotes count (`model="o1"`), so a variable named `o1` or a
comment like `# moved off gpt-4` doesn't fail the build. In config files, shell scripts and docs,
unquoted IDs count too.

To silence a line, add `endofmodel: ignore` anywhere on it:

```python
LEGACY_MODEL = "gpt-4o-2024-05-13"  # endofmodel: ignore
```

### GitHub Action

Findings show up as comments **on the exact lines** of the pull request:

```yaml
# .github/workflows/endofmodel.yml
name: endofmodel
on: [pull_request]

jobs:
  scan:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: Agentdrops/endofmodel@v0.6.1
        with:
          fail-under-days: 30
```

To also get them as alerts in the **Security → Code scanning** tab, upload the SARIF report
(public repos, or private repos with GitHub Advanced Security):

```yaml
    permissions:
      contents: read
      security-events: write
      actions: read  # private repos only
    steps:
      - uses: actions/checkout@v4
      - uses: Agentdrops/endofmodel@v0.6.1
        with:
          upload-sarif: true
```

| Input | Default | Description |
|---|---|---|
| `path` | `.` | Files or folders to scan, separated by spaces |
| `fail-under-days` | `30` | Fail if a model is retired or retires within this many days |
| `fail-on-findings` | `true` | Set to `false` to report without failing the job |
| `annotations` | `true` | Show findings as annotations on the PR diff |
| `sarif-file` | `endofmodel.sarif` | Where to write the SARIF report (empty to skip) |
| `upload-sarif` | `false` | Upload the report to GitHub code scanning |
| `version` | *(action's version)* | endofmodel version to install from PyPI |
| `python-version` | `3.12` | Python used to run endofmodel (your PATH is untouched) |

Outputs: `failed` (`"true"`/`"false"`), `findings` (count), `sarif-file` (path). A summary
of the scan is also added to the job summary page.

### pre-commit

Stop a retired model before it's committed:

```yaml
# .pre-commit-config.yaml
repos:
  - repo: https://github.com/Agentdrops/endofmodel
    rev: v0.6.1
    hooks:
      - id: endofmodel
        # args: [--fail-under-days, "14"]
```

### Other CI systems

The CLI works anywhere Python runs. Use the exit code to fail the job, and pick an output
format for your tools:

```bash
pip install endofmodel
endofmodel scan .                                          # text, exit 1 on failure
endofmodel scan . --format sarif -o endofmodel.sarif      # SARIF 2.1.0 for code-review tools
endofmodel scan . --format json                            # for your own scripts
```

[SARIF](https://sarifweb.azurewebsites.net/) is the standard format that most code-scanning
and review tools read.

## Reference

### CLI

| Command | Description |
|---|---|
| `endofmodel check MODEL [MODEL...]` | Look up model IDs. `--provider`, `--json` |
| `endofmodel list` | List the registry. `--provider`, `--upcoming DAYS`, `--json` |
| `endofmodel scan [PATH...]` | Scan files/folders. `--fail-under-days N`, `--format text\|json\|sarif\|github`, `-o FILE` |
| `endofmodel update` | Download the latest deprecation data now |
| `endofmodel --version` | Print the installed version and the data version in use |

`check`, `scan` and `list` look for new data at most once a day; add `--offline` to skip that.

Exit codes for `scan`: `0` passed, `1` the gate failed, `2` usage error.

### Python API

| Function | Use it to |
|---|---|
| `check(model, provider=None)` | Get a `ModelStatus` for one model |
| `assert_models_ok(models, fail_under_days=0)` | Raise `ModelExpiringError` if any model is retired or retiring soon |
| `http_client()` / `async_http_client()` | Create an HTTP client that warns on live SDK calls. `library="httpx"` for SDKs that need plain httpx (Groq, Cohere, Mistral) |
| `wrap(client)` | Attach the same warnings to an existing OpenAI/Anthropic client |
| `on_event(fn)` | Run `fn(event)` on every new warning |
| `translate_errors(model=None)` | Turn a retired model's 404 into `ModelRetiredError`, and "model not found" for an unrecorded model into `ModelNotFoundError` |
| `scan(path)` | Scan a file or folder from Python; returns findings |
| `refresh(force=False)` | Download new deprecation data if due (never raises) |
| `data_info()` | Which data is in use: bundled or downloaded, its version and age |

### Configuration

| Environment variable | Effect |
|---|---|
| `ENDOFMODEL_REGISTRY_DIR` | Add or override entries with a folder of registry JSON files |
| `ENDOFMODEL_OFFLINE=1` | Never download new data |
| `ENDOFMODEL_AUTO_UPDATE=1` | Let the library (not only the CLI) download new data, once a day |
| `ENDOFMODEL_REFRESH_HOURS` | How often to check for new data (default `24`) |
| `ENDOFMODEL_CACHE_DIR` | Where to save downloaded data (default `~/.cache/endofmodel`) |

## Where the data comes from

The registry is a set of JSON files in [`src/endofmodel/data/`](https://github.com/Agentdrops/endofmodel/tree/main/src/endofmodel/data), one per
provider:

| Provider | Source |
|---|---|
| OpenAI, Gemini, Mistral, Cohere, AI21 | Synced every day from each provider's official deprecation page. |
| xAI, DeepSeek, Perplexity, Alibaba (Qwen, Wan), inclusionAI, Nace AI, Recraft, Thinking Machines | Copied by hand from each provider's official deprecation, models or changelog page, which the daily sync watches for changes. One exception: inclusionAI's page doesn't mention `lingsante-3.1-air-vl`, so its date is OpenRouter's. |
| Groq, Fireworks AI, Together AI | From each host's official deprecation page or changelog: Groq's and Together's are synced every day, Fireworks' changelog is copied by hand. Hosts retire models on their own dates, so use the host's prefix (`groq/...`, `fireworks_ai/...`, `together_ai/...`) or pass `provider=`. An ID two hosts retire on different dates is not guessed without one. |
| Microsoft Foundry (Azure OpenAI) | Synced every day from Microsoft's [model retirement schedule](https://learn.microsoft.com/en-us/azure/foundry/openai/concepts/model-retirement-schedule). Azure sets its own dates. Use `azure/<model>-<version>` (or a deployment named after the model); other deployment names say nothing about the model and are left alone. |
| Anthropic | Retirement dates synced every day from Anthropic's [model deprecations](https://platform.claude.com/docs/en/about-claude/model-deprecations) page. The list of active models is updated by hand from the models overview page. |
| OpenRouter | Synced every day from OpenRouter's public model API: every model it lists (an ID not on the list shows as unknown), plus expiry dates. Also Z.ai, Moonshot, Microsoft and Upstage expiries. |
| Amazon Bedrock | Synced every day from AWS's [Bedrock model lifecycle](https://docs.aws.amazon.com/bedrock/latest/userguide/model-lifecycle-legacy.html) page. Bedrock sets its own dates, which can differ from the model author's. |
| Google Vertex AI | Synced every day from Google's [Gemini model versions](https://docs.cloud.google.com/gemini/platform/models/model-versions) and [open model deprecations](https://docs.cloud.google.com/gemini-enterprise-agent-platform/models/deprecations/open-models) pages; partner models such as Claude are copied by hand from the [partner model deprecations](https://docs.cloud.google.com/gemini/platform/models/deprecations/partner-models) page, which the daily sync watches for changes. Google sets its own dates on Vertex, for Claude and Gemini alike. |

Each entry links to the official notice, so you can always check the source.

Every day, with no API keys, a bot reads each provider's official deprecation page: new
deprecations and changed retirement dates in its tables go straight into the bot PR, and
changes on changelog-style pages are reported for a person to copy. It also cross-checks the data
against [deprecations.info](https://deprecations.info), [LiteLLM's model
list](https://github.com/BerriAI/litellm) and [models.dev](https://models.dev) (models they list
that we don't, and dates that differ). All of this arrives as one bot PR, which merges itself
once the tests pass. The CLI, GitHub Action and pre-commit hook pick up the new data on their
next run (see [Getting new data without upgrading](#getting-new-data-without-upgrading)); the
library and runtime guard only when you opt in. It waits for a person
instead in two cases: it is held as a draft PR marked HOLD if a model disappeared, a retirement
date moved earlier, a provider lost entries, or a model list dropped sharply; and it is marked
REVIEW if an official page shows a model ID endofmodel doesn't have yet, for a person to add,
or if there is a new or changed disagreement no script may settle (OpenRouter against a
hand-curated date, a cross-check feed with a different date). A disagreement already seen in a
merged PR doesn't ask again until it changes. Either way the PR asks the maintainer for a
review and waits.

### Getting new data without upgrading

Every merged data change is also published at a fixed URL
([`registry/v1/`](https://github.com/Agentdrops/endofmodel/tree/main/registry/v1)).
From 0.4.0, endofmodel downloads it and uses it instead of the data in the package:

- **CLI, GitHub Action, pre-commit:** checks at most once a day, when you run it. Nothing
  runs in the background.
- **Library and runtime guard:** no network calls unless you set `ENDOFMODEL_AUTO_UPDATE=1`
  or call `endofmodel.refresh()`.
- **Offline or blocked:** uses the last saved copy, then the data in the package. It never
  fails because of the network.
- **Docker / locked-down production:** run `endofmodel update` at build time, then set
  `ENDOFMODEL_OFFLINE=1`.

## FAQ

**Does it send my prompts or model names anywhere?**
No. Every check runs locally. The only network call endofmodel makes is downloading the
public deprecation data (two JSON files from GitHub, a plain GET with nothing about you or
your code), from the CLI at most once a day. `ENDOFMODEL_OFFLINE=1` turns it off.

**How do I get new deprecation dates?**
Automatically, from 0.4.0: the CLI downloads new data at most once a day, and
`endofmodel update` gets it right away. No upgrade needed. To add your own data, point
`ENDOFMODEL_REGISTRY_DIR` at a folder of JSON files in the same format.

**Will it slow down my API calls?**
No. It reads the model name from the request and the response; the lookup is an in-memory
dictionary. It never retries, delays or blocks a call.

**A date is wrong, or a model is missing.**
Please open a PR: it's a one-line JSON edit. See [`CONTRIBUTING.md`](https://github.com/Agentdrops/endofmodel/blob/main/CONTRIBUTING.md).

**Amazon Bedrock and Vertex AI model IDs?**
Yes. Bedrock IDs work in every form AWS uses: base IDs (`anthropic.claude-3-5-sonnet-20241022-v2:0`,
`meta.llama3-1-70b-instruct-v1:0`), context-window variants (`...-v1:0:200k`), cross-region
inference profiles (`us.`, `eu.`, `apac.`, `jp.`, `au.`, `ca.`, `in.`, `us-gov.`, `global.`), ARNs
(`arn:aws:bedrock:...:foundation-model/...` and `...:inference-profile/...`) and LiteLLM's
`bedrock/converse/...`. They are checked against **Bedrock's own** retirement dates: Claude
Sonnet 4.5, for example, retired on Anthropic's API on 2026-11-30 but runs on Bedrock until
2027-04-08. A Bedrock ID with no Bedrock record whose model the author has retired (such as
`anthropic.claude-v2:1`) is reported as unknown, never as healthy. Vertex AI IDs
(`claude-sonnet-4-5@20250929`, `publishers/anthropic/models/...`, `vertex_ai/...`) work the same
way against **Google's own** schedule: Claude 3 Haiku retired on Anthropic's API on 2026-04-20
but ran on Vertex until 2026-08-23, and Google still serves Claude Opus 4.1 after Anthropic's
API retired it. Plain IDs such as `claude-opus-4-1-20250805` always mean Anthropic's API. The
runtime guard also reads the model from Bedrock (including FIPS, dual-stack and China hosts) and
Vertex request URLs.

**Azure OpenAI?**
Not yet. Azure calls models by deployment names you choose, which say nothing about the model.

> Dates can change. Confirm against the linked notice before you migrate.

## More

- [`examples/`](https://github.com/Agentdrops/endofmodel/tree/main/examples): complete, runnable scripts for each feature
- [`CONTRIBUTING.md`](https://github.com/Agentdrops/endofmodel/blob/main/CONTRIBUTING.md): how to fix a date or add a model
- [`CHANGELOG.md`](https://github.com/Agentdrops/endofmodel/blob/main/CHANGELOG.md): what changed in each release

**Next up:** Azure OpenAI and Gemini-on-Vertex schedules; automatic scraping of the
official deprecation pages.

## License

[Apache-2.0](https://github.com/Agentdrops/endofmodel/blob/main/LICENSE)
