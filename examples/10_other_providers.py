"""Warn on calls to Azure OpenAI, DeepSeek, Together, Groq, Mistral, Cohere and other providers.

The guard hooks into httpx, not into one SDK, so any SDK built on httpx works. It reads the
provider from the API host, so each call is checked against that provider's own dates.

pip install "endofmodel[guard]" openai
pip install groq mistralai cohere   # only for the native SDKs at the end

The first part needs no API key. Each live section runs only when its API key is set.
"""

import logging
import os

from openai import AzureOpenAI, OpenAI

import endofmodel

logging.basicConfig(level=logging.WARNING)

# Hosts retire models on their own dates. Without a live call, say which host you mean,
# either with a LiteLLM-style prefix or with provider=.
print(endofmodel.check("groq/gemma-7b-it").describe())
# groq/gemma-7b-it (groq) was retired on 2024-12-18 and no longer works -> use gemma2-9b-it [...]
print(endofmodel.check("gemma-7b-it", provider="groq").describe())
# gemma-7b-it (groq) was retired on 2024-12-18 and no longer works -> use gemma2-9b-it [...]

# Azure sets its own dates: the same model ID retires on a different day than on OpenAI.
print(endofmodel.check("azure/gpt-4o-mini").describe())
# azure/gpt-4o-mini (azure) is deprecated and retires on 2027-04-14 (121 days left)
#   -> use gpt-6-luna [...]
print(endofmodel.check("gpt-4o-mini").describe())
# gpt-4o-mini (openai) is deprecated and retires on 2027-01-14 (31 days left)
#   -> use gpt-6-luna [...]

print(endofmodel.check("deepseek-chat").describe())
# deepseek-chat (deepseek) was retired on 2026-07-24 and no longer works -> use deepseek-flash [...]
print(endofmodel.check("together_ai/openai/gpt-oss-120b").describe())
# together_ai/openai/gpt-oss-120b (together) was retired on 2026-12-09 and no longer works
#   -> use zai-org/glm-5.3-flash [...]
print(endofmodel.check("command-r-03-2024").describe())
# command-r-03-2024 (cohere) is deprecated (retirement date not announced yet)
#   -> use command-r-08-2024 [...]


def ask(client: OpenAI, model: str) -> None:
    try:
        with endofmodel.translate_errors():
            reply = client.chat.completions.create(
                model=model,
                messages=[{"role": "user", "content": "Say hi in three words."}],
                max_tokens=20,
            )
        print(reply.choices[0].message.content)
    except endofmodel.ModelRetiredError as err:  # the provider turned the model off
        print(err)


# OpenAI-compatible APIs: point the OpenAI SDK at the provider and pass the guard's client.
# The same works for https://api.x.ai/v1, https://api.groq.com/openai/v1,
# https://api.fireworks.ai/inference/v1, https://api.perplexity.ai, DashScope and others.
if os.environ.get("DEEPSEEK_API_KEY"):
    deepseek = OpenAI(
        base_url="https://api.deepseek.com",
        api_key=os.environ["DEEPSEEK_API_KEY"],
        http_client=endofmodel.http_client(),
    )
    ask(deepseek, "deepseek-chat")
    # Expected output (not captured: no DeepSeek key was at hand):
    # WARNING:endofmodel:endofmodel: deepseek-chat (deepseek) was retired on 2026-07-24 [...]
    # deepseek-chat (deepseek) was retired on 2026-07-24 and no longer works -> use deepseek-flash

if os.environ.get("TOGETHER_API_KEY"):
    together = OpenAI(
        base_url="https://api.together.xyz/v1",
        api_key=os.environ["TOGETHER_API_KEY"],
        http_client=endofmodel.http_client(),
    )
    ask(together, "openai/gpt-oss-120b")

# Azure OpenAI / Microsoft Foundry: the deployment name is checked against Azure's dates.
# Name deployments after the model ("gpt-4o-mini"), or endofmodel can't tell which model
# a deployment runs ("my-chat" says nothing about the model, so it is left alone).
if os.environ.get("AZURE_OPENAI_API_KEY") and os.environ.get("AZURE_OPENAI_ENDPOINT"):
    azure = AzureOpenAI(
        azure_endpoint=os.environ["AZURE_OPENAI_ENDPOINT"],
        api_version="2024-10-21",
        http_client=endofmodel.http_client(),
    )
    ask(azure, "gpt-4o-mini")
    # Expected output (not captured: no Azure key was at hand), then the model's reply:
    # WARNING:endofmodel:endofmodel: gpt-4o-mini (azure) is deprecated and retires on 2027-04-14
    #   (121 days left) -> use gpt-6-luna [...]

# Native SDKs built on plain httpx (not httpx2) need library="httpx".
if os.environ.get("GROQ_API_KEY"):
    from groq import Groq

    groq = Groq(http_client=endofmodel.http_client(library="httpx"))
    # or attach to a client that already exists: groq = endofmodel.wrap(Groq())
    try:
        with endofmodel.translate_errors():
            groq.chat.completions.create(
                model="gemma-7b-it", messages=[{"role": "user", "content": "Hi"}]
            )
    except endofmodel.ModelRetiredError as err:
        print(err)

if os.environ.get("MISTRAL_API_KEY"):
    from mistralai.client import Mistral

    mistral = Mistral(
        api_key=os.environ["MISTRAL_API_KEY"],
        client=endofmodel.http_client(library="httpx"),
    )
    reply = mistral.chat.complete(
        model="mistral-large-2512", messages=[{"role": "user", "content": "Say hi in three words."}]
    )
    print(reply.choices[0].message.content)

if os.environ.get("CO_API_KEY"):
    import cohere

    co = cohere.ClientV2(httpx_client=endofmodel.http_client(library="httpx"))
    reply = co.chat(
        model="command-r-03-2024", messages=[{"role": "user", "content": "Say hi in three words."}]
    )
    print(reply.message.content[0].text)
