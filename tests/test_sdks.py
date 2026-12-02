"""The guard with the real OpenAI and Anthropic SDKs, which now use httpx2."""

import json

import pytest

import endofmodel
from endofmodel import DeprecatedModelWarning, ModelRetiredError

httpx2 = pytest.importorskip("httpx2")


def _chat(request):
    model = json.loads(request.content)["model"]
    return httpx2.Response(
        200,
        json={
            "id": "c",
            "object": "chat.completion",
            "created": 0,
            "model": model,
            "choices": [
                {
                    "index": 0,
                    "finish_reason": "stop",
                    "message": {"role": "assistant", "content": "hi"},
                }
            ],
        },
    )


def _message(request):
    model = json.loads(request.content)["model"]
    return httpx2.Response(
        200,
        json={
            "id": "m",
            "type": "message",
            "role": "assistant",
            "model": model,
            "content": [{"type": "text", "text": "hi"}],
            "stop_reason": "end_turn",
            "stop_sequence": None,
            "usage": {"input_tokens": 1, "output_tokens": 1},
        },
    )


HI = [{"role": "user", "content": "x"}]


def _gone(request):
    return httpx2.Response(404, json={"error": {"code": "model_not_found", "message": "gone"}})


def test_http_client_prefers_httpx2():
    assert isinstance(endofmodel.http_client(), httpx2.Client)
    assert isinstance(endofmodel.async_http_client(), httpx2.AsyncClient)


def test_http_client_follows_transport_library():
    httpx = pytest.importorskip("httpx")
    client = endofmodel.http_client(transport=httpx.MockTransport(lambda r: None))
    assert isinstance(client, httpx.Client)


# --------------------------------------------------------------------------- Anthropic

anthropic = pytest.importorskip("anthropic")


def _anthropic(handler, *, cls=None, guard=True):
    cls = cls or anthropic.Anthropic
    make = endofmodel.async_http_client if cls is anthropic.AsyncAnthropic else None
    if guard:
        make = make or endofmodel.http_client
        http = make(transport=httpx2.MockTransport(handler))
    else:
        http = httpx2.Client(transport=httpx2.MockTransport(handler))
    return cls(api_key="sk-ant-test", max_retries=0, http_client=http)


def test_anthropic_http_client(events):
    client = _anthropic(_message)
    with pytest.warns(DeprecatedModelWarning):
        out = client.messages.create(model="test-deprecated-model", max_tokens=5, messages=HI)
    assert out.content[0].text == "hi"
    assert [e.kind for e in events] == ["deprecated"]


def test_anthropic_wrap_existing_client(events):
    client = endofmodel.wrap(_anthropic(_message, guard=False))
    client.messages.create(model="test-deprecated-model", max_tokens=5, messages=HI)
    assert [e.kind for e in events] == ["deprecated"]


def test_wrap_default_anthropic_client():
    client = anthropic.Anthropic(api_key="sk-ant-test")
    assert endofmodel.wrap(client) is client


async def test_anthropic_async(events):
    client = _anthropic(_message, cls=anthropic.AsyncAnthropic)
    await client.messages.create(model="test-deprecated-model", max_tokens=5, messages=HI)
    assert [e.kind for e in events] == ["deprecated"]


def test_anthropic_translate_errors():
    client = _anthropic(_gone)
    with pytest.raises(ModelRetiredError, match="test-new-model"):
        with endofmodel.translate_errors():
            client.messages.create(model="test-retired-model", max_tokens=5, messages=HI)


# --------------------------------------------------------------------------- OpenAI

openai = pytest.importorskip("openai")


def test_openai_with_httpx2_client(events):
    client = openai.OpenAI(
        api_key="sk-test",
        max_retries=0,
        http_client=endofmodel.http_client(transport=httpx2.MockTransport(_chat)),
    )
    client.chat.completions.create(model="test-deprecated-model", messages=[])
    assert [e.kind for e in events] == ["deprecated"]


def test_wrap_default_openai_client(events):
    client = openai.OpenAI(api_key="sk-test", max_retries=0)
    client._client._transport = httpx2.MockTransport(_chat)  # keep the SDK's own client
    endofmodel.wrap(client)
    client.chat.completions.create(model="test-deprecated-model", messages=[])
    assert [e.kind for e in events] == ["deprecated"]
