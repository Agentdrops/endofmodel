import json
import warnings

import httpx
import pytest

import endofmodel
from endofmodel import (
    DeprecatedModelWarning,
    ModelRedirectedWarning,
    ModelRetiredError,
    RetiredModelWarning,
)


def _handler(served_model=None, status=200, key="model"):
    def handle(request):
        body = json.loads(request.content or b"{}")
        model = served_model or body.get("model", "x")
        return httpx.Response(status, json={key: model, "ok": True})

    return handle


def _post(client, model, url="https://api.openai.com/v1/chat/completions", **extra):
    return client.post(url, json={"model": model, "messages": [], **extra})


def test_warns_on_deprecated_request(events):
    client = endofmodel.http_client(transport=httpx.MockTransport(_handler()))
    with pytest.warns(DeprecatedModelWarning, match="test-new-model"):
        r = _post(client, "test-deprecated-model")
    assert r.json()["ok"]  # response body still readable after the hook read it
    assert [e.kind for e in events] == ["deprecated"]


def test_reported_once_per_process(events):
    client = endofmodel.http_client(transport=httpx.MockTransport(_handler()))
    for _ in range(3):
        _post(client, "test-deprecated-model")
    assert len(events) == 1


def test_retired_request_warns(events):
    client = endofmodel.http_client(transport=httpx.MockTransport(_handler(status=404)))
    with pytest.warns(RetiredModelWarning):
        _post(client, "test-retired-model")
    assert events[0].kind == "retired"


def test_active_model_is_silent(events):
    client = endofmodel.http_client(transport=httpx.MockTransport(_handler()))
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        _post(client, "some-current-model")
    assert events == []


def test_detects_silent_redirect(events):
    client = endofmodel.http_client(
        transport=httpx.MockTransport(_handler(served_model="totally-other-model"))
    )
    with pytest.warns(ModelRedirectedWarning, match="totally-other-model"):
        _post(client, "some-current-model")
    assert events[-1].kind == "redirected"
    assert events[-1].served_model == "totally-other-model"


@pytest.mark.parametrize(
    "requested,served",
    [
        ("gpt-4o", "gpt-4o-2024-08-06"),  # alias -> dated snapshot is normal
        ("claude-x-latest", "claude-x-2026"),  # moving alias
        ("models/foo", "foo"),
    ],
)
def test_no_false_redirects(events, requested, served):
    client = endofmodel.http_client(transport=httpx.MockTransport(_handler(served_model=served)))
    _post(client, requested)
    assert [e for e in events if e.kind == "redirected"] == []


def test_streaming_responses_are_not_buffered(events):
    client = endofmodel.http_client(transport=httpx.MockTransport(_handler(served_model="other")))
    _post(client, "some-current-model", stream=True)
    assert events == []


def test_gemini_model_in_url_path(events):
    def handle(request):
        return httpx.Response(200, json={"modelVersion": "test-gemini-new"})

    client = endofmodel.http_client(transport=httpx.MockTransport(handle))
    url = "https://generativelanguage.googleapis.com/v1beta/models/test-gemini-soon:generateContent"
    with pytest.warns(DeprecatedModelWarning):
        client.post(url, json={"contents": []})
    kinds = [e.kind for e in events]
    assert kinds == ["deprecated", "redirected"]


def test_existing_event_hooks_are_kept():
    calls = []
    client = endofmodel.http_client(
        transport=httpx.MockTransport(_handler()),
        event_hooks={"request": [lambda r: calls.append("mine")]},
    )
    _post(client, "x")
    assert calls == ["mine"]


def test_listener_errors_do_not_break_requests():
    @endofmodel.on_event
    def broken(event):
        raise RuntimeError("boom")

    client = endofmodel.http_client(transport=httpx.MockTransport(_handler()))
    assert _post(client, "test-deprecated-model").status_code == 200


async def test_async_client(events):
    async with endofmodel.async_http_client(transport=httpx.MockTransport(_handler("other"))) as c:
        r = await c.post(
            "https://api.openai.com/v1/chat/completions", json={"model": "test-deprecated-model"}
        )
    assert r.json()["ok"]
    assert [e.kind for e in events] == ["deprecated", "redirected"]


def test_translate_errors_from_response_request():
    class FakeSDKError(Exception):
        status_code = 404

        def __init__(self):
            req = httpx.Request(
                "POST",
                "https://api.openai.com/v1/chat/completions",
                json={"model": "test-retired-model"},
            )
            self.response = httpx.Response(404, request=req)

    with pytest.raises(ModelRetiredError, match="test-new-model") as exc:
        with endofmodel.translate_errors():
            raise FakeSDKError()
    assert isinstance(exc.value.__cause__, FakeSDKError)


def test_translate_errors_explicit_model_and_passthrough():
    class E(Exception):
        code = 400

    with pytest.raises(ModelRetiredError):
        with endofmodel.translate_errors(model="test-retired-model"):
            raise E()
    with pytest.raises(E):  # not a retired model -> original error untouched
        with endofmodel.translate_errors(model="test-deprecated-model"):
            raise E()
    with pytest.raises(ValueError):
        with endofmodel.translate_errors(model="test-retired-model"):
            raise ValueError("unrelated")


# ------------------------------------------------------------------ real SDK end-to-end

openai = pytest.importorskip("openai")


def _openai_handler(request):
    body = json.loads(request.content)
    return httpx.Response(
        200,
        json={
            "id": "x",
            "object": "chat.completion",
            "created": 0,
            "model": body["model"],
            "choices": [
                {
                    "index": 0,
                    "finish_reason": "stop",
                    "message": {"role": "assistant", "content": "hi"},
                }
            ],
        },
    )


def test_openai_sdk_end_to_end(events):
    client = openai.OpenAI(
        api_key="sk-test",
        max_retries=0,
        http_client=endofmodel.http_client(transport=httpx.MockTransport(_openai_handler)),
    )
    with pytest.warns(DeprecatedModelWarning):
        out = client.chat.completions.create(
            model="test-deprecated-model", messages=[{"role": "user", "content": "hi"}]
        )
    assert out.choices[0].message.content == "hi"
    assert events[0].kind == "deprecated"


def test_openai_wrap_existing_client(events):
    client = openai.OpenAI(
        api_key="sk-test",
        max_retries=0,
        http_client=httpx.Client(transport=httpx.MockTransport(_openai_handler)),
    )
    endofmodel.wrap(client)
    client.chat.completions.create(model="test-deprecated-model", messages=[])
    assert events and events[0].kind == "deprecated"


def test_openai_translate_errors_real_sdk():
    def gone(request):
        return httpx.Response(
            404, json={"error": {"code": "model_not_found", "message": "The model does not exist"}}
        )

    client = openai.OpenAI(
        api_key="sk-test",
        max_retries=0,
        http_client=endofmodel.http_client(transport=httpx.MockTransport(gone)),
    )
    with pytest.raises(ModelRetiredError, match="test-new-model"):
        with endofmodel.translate_errors():
            client.chat.completions.create(model="test-retired-model", messages=[])


def test_wrap_rejects_unknown_objects():
    with pytest.raises(TypeError):
        endofmodel.wrap(object())


@pytest.mark.asyncio
async def test_first_auto_update_does_not_block_the_event_loop(monkeypatch, events):
    import asyncio
    import time

    from endofmodel import registry, remote

    monkeypatch.setenv("ENDOFMODEL_AUTO_UPDATE", "1")
    monkeypatch.delenv("ENDOFMODEL_OFFLINE")  # refresh() is faked below: no network
    monkeypatch.setattr(registry, "_auto_checked", False)
    monkeypatch.setattr(remote, "refresh", lambda *a, **k: time.sleep(0.3))  # slow download
    ticks = 0

    async def ticker():
        nonlocal ticks
        while True:
            ticks += 1
            await asyncio.sleep(0.01)

    tick = asyncio.create_task(ticker())
    client = endofmodel.async_http_client(transport=httpx.MockTransport(_handler()))
    await client.post(
        "https://api.openai.com/v1/chat/completions", json={"model": "test-deprecated-model"}
    )
    tick.cancel()
    assert ticks > 10  # the loop kept running during the 0.3 s download
    assert [e.kind for e in events] == ["deprecated"]
