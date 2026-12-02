"""Warn on Anthropic API calls that use a deprecated or retired model.

pip install "endofmodel[guard]" anthropic
export ANTHROPIC_API_KEY=sk-ant-...
"""

import asyncio
import logging

from anthropic import Anthropic, AsyncAnthropic

import endofmodel

logging.basicConfig(level=logging.WARNING)

client = Anthropic(http_client=endofmodel.http_client())

message = client.messages.create(
    model="claude-opus-4-5-20251101",
    max_tokens=50,
    messages=[{"role": "user", "content": "Say hi in three words."}],
)
print(message.content[0].text)
# WARNING:endofmodel:endofmodel: claude-opus-4-5-20251101 (anthropic) is deprecated and retires
#   on 2027-01-22 (51 days left) -> use claude-opus-5-5 [...]
# Hello there, friend!

# Already have a client? Attach the guard to it.
existing = endofmodel.wrap(Anthropic())


async def main() -> None:
    aclient = AsyncAnthropic(http_client=endofmodel.async_http_client())
    message = await aclient.messages.create(
        model="claude-opus-5-5",
        max_tokens=50,
        messages=[{"role": "user", "content": "Say hi in three words."}],
    )
    print(message.content[0].text)
    # Hi there, friend!   (current model: no warning)


asyncio.run(main())
