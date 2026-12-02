"""Warn on LiteLLM calls that use a deprecated or retired model, for any provider.

pip install "endofmodel[litellm]"
export OPENAI_API_KEY=sk-...
"""

import asyncio
import logging

import litellm

from endofmodel.integrations.litellm import install

logging.basicConfig(level=logging.WARNING)

install()  # adds the endofmodel callback to litellm.callbacks

reply = litellm.completion(
    model="gpt-5-mini",
    messages=[{"role": "user", "content": "Say hi in three words."}],
)
print(reply.choices[0].message.content)
# WARNING:endofmodel:endofmodel: gpt-5-mini (openai) is deprecated and retires on 2026-12-11
#   (9 days left) -> use gpt-6.1-terra [...]
# Hello there, friend!


async def main() -> None:
    # Async calls, the Router and streaming are covered too. Each model is reported once.
    reply = await litellm.acompletion(
        model="gpt-6-luna",
        messages=[{"role": "user", "content": "Say hi in three words."}],
    )
    print(reply.choices[0].message.content)
    # Hey, hello there!   (current model: no warning)


asyncio.run(main())

# Through OpenRouter, LiteLLM tells endofmodel where the model is served, so you get
# OpenRouter's own retirement dates:
#   litellm.completion(model="openrouter/openai/gpt-5", messages=[...])
#   WARNING:endofmodel:endofmodel: openai/gpt-5 (via OpenRouter) is deprecated ...
#
# LiteLLM proxy (config.yaml):
#   litellm_settings:
#     callbacks: endofmodel.integrations.litellm.handler
