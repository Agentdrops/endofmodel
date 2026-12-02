"""Warn on OpenAI API calls that use a deprecated or retired model.

pip install "endofmodel[guard]" openai
export OPENAI_API_KEY=sk-...
"""

import asyncio
import logging

from openai import AsyncOpenAI, OpenAI

import endofmodel

logging.basicConfig(level=logging.WARNING)

client = OpenAI(http_client=endofmodel.http_client())

reply = client.chat.completions.create(
    model="gpt-5-mini",
    messages=[{"role": "user", "content": "Say hi in three words."}],
)
print(reply.choices[0].message.content)
# WARNING:endofmodel:endofmodel: gpt-5-mini (openai) is deprecated and retires on 2026-12-11
#   (9 days left) -> use gpt-6.1-terra [...]
# Hello there, friend!

# Each model is reported once per process, so this logs nothing new.
response = client.responses.create(model="gpt-5-mini", input="Say hi in three words.")
print(response.output_text)
# Hi, how's it going?

# Already have a client? Attach the guard to it.
existing = endofmodel.wrap(OpenAI())


async def main() -> None:
    aclient = AsyncOpenAI(http_client=endofmodel.async_http_client())
    reply = await aclient.chat.completions.create(
        model="gpt-6-luna",
        messages=[{"role": "user", "content": "Say hi in three words."}],
    )
    print(reply.choices[0].message.content)
    # Hey, hello there!   (current model: no warning)


asyncio.run(main())
