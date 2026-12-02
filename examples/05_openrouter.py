"""Check models you call through OpenRouter, using OpenRouter's own retirement dates.

pip install "endofmodel[guard]" openai
export OPENROUTER_API_KEY=sk-or-...
"""

import logging
import os

from openai import OpenAI

import endofmodel

logging.basicConfig(level=logging.WARNING)

print(endofmodel.check("anthropic/claude-opus-4.5", provider="openrouter").describe())
# anthropic/claude-opus-4.5 (anthropic) is deprecated and retires on 2027-01-22 (51 days left)
#   -> use claude-opus-5-5 [...]

print(endofmodel.check("openrouter/openai/gpt-5-mini").describe())  # LiteLLM-style ID
# openrouter/openai/gpt-5-mini (via OpenRouter) is deprecated and retires on 2026-12-11
#   (9 days left) -> use gpt-6.1-terra [...]

client = OpenAI(
    base_url="https://openrouter.ai/api/v1",
    api_key=os.environ["OPENROUTER_API_KEY"],
    http_client=endofmodel.http_client(),
)
reply = client.chat.completions.create(
    model="openai/gpt-5",
    messages=[{"role": "user", "content": "Say hi in three words."}],
)
print(reply.choices[0].message.content)
# WARNING:endofmodel:endofmodel: openai/gpt-5 (via OpenRouter) is deprecated and retires on
#   2026-12-11 (9 days left) -> use gpt-6.2-sol [...]
# Hello there, friend!
