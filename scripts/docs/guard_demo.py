"""Demo for demo-guard.svg: real endofmodel hooks on a real OpenAI client.

Only the HTTP response is faked (no API key or network needed). gpt-4o "answers" as
gpt-6.1-terra to show the redirect warning.
"""

import json
import warnings

import httpx
from openai import OpenAI

import endofmodel

warnings.simplefilter("default")


def fake_api(request: httpx.Request) -> httpx.Response:
    body = json.loads(request.content)
    served = "gpt-6.1-terra" if body["model"] == "gpt-4o" else body["model"]
    return httpx.Response(
        200,
        json={
            "id": "x",
            "object": "chat.completion",
            "created": 0,
            "model": served,
            "choices": [
                {
                    "index": 0,
                    "finish_reason": "stop",
                    "message": {"role": "assistant", "content": "hi"},
                }
            ],
        },
    )


client = OpenAI(
    api_key="sk-demo", http_client=endofmodel.http_client(transport=httpx.MockTransport(fake_api))
)
client.chat.completions.create(model="gpt-5-mini", messages=[{"role": "user", "content": "hi"}])
client.chat.completions.create(model="gpt-4o", messages=[{"role": "user", "content": "hi"}])
