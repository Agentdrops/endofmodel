"""Warn on LangChain calls that use a deprecated or retired model.

pip install "endofmodel[langchain]" langchain-openai
export OPENAI_API_KEY=sk-...
"""

import asyncio
import logging

from langchain_core.prompts import ChatPromptTemplate
from langchain_openai import ChatOpenAI

from endofmodel.integrations.langchain import EndOfModelCallbackHandler

logging.basicConfig(level=logging.WARNING)

# Attach the handler to a model...
llm = ChatOpenAI(model="gpt-5-mini", callbacks=[EndOfModelCallbackHandler()])
print(llm.invoke("Say hi in three words.").content)
# WARNING:endofmodel:endofmodel: gpt-5-mini (openai) is deprecated and retires on 2026-12-11
#   (9 days left) -> use gpt-6.1-terra [...]
# Hello there, friend!

# ...or pass it per call, so it covers every model inside a chain.
chain = ChatPromptTemplate.from_template("Translate to French: {text}") | ChatOpenAI(
    model="gpt-6-luna"
)
config = {"callbacks": [EndOfModelCallbackHandler()]}
print(chain.invoke({"text": "good morning"}, config=config).content)
# Bonjour   (current model: no warning)


async def main() -> None:
    reply = await ChatOpenAI(model="gpt-6-luna").ainvoke("Say hi in three words.", config=config)
    print(reply.content)
    # Hey, hello there!


asyncio.run(main())

# ChatAnthropic, ChatGoogleGenerativeAI, ChatVertexAI and AzureChatOpenAI work the same way.
# A ChatOpenAI pointed at OpenRouter (base_url="https://openrouter.ai/api/v1") is detected
# automatically and gets OpenRouter's retirement dates. Behind another proxy, say where the
# model is served: EndOfModelCallbackHandler(provider="openrouter").
