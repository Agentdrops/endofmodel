import json

import pytest

pytest.importorskip("langchain_core")
langchain_openai = pytest.importorskip("langchain_openai")
httpx = pytest.importorskip("httpx")

from endofmodel.integrations.langchain import EndOfModelCallbackHandler  # noqa: E402


def _transport(served=None):
    def handle(request):
        body = json.loads(request.content)
        return httpx.Response(
            200,
            json={
                "id": "x",
                "object": "chat.completion",
                "created": 0,
                "model": served or body["model"],
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": "hi"},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
            },
        )

    return httpx.MockTransport(handle)


def chat(model, served=None, **kw):
    return langchain_openai.ChatOpenAI(
        model=model,
        api_key="sk-test",
        http_client=httpx.Client(transport=_transport(served)),
        http_async_client=httpx.AsyncClient(transport=_transport(served)),
        **kw,
    )


def test_warns_on_deprecated_model(events):
    handler = EndOfModelCallbackHandler()
    chat("test-deprecated-model", callbacks=[handler]).invoke("hi")
    assert [(e.kind, e.status.provider) for e in events] == [("deprecated", "openai")]
    assert handler._runs == {}  # no per-run state left behind


def test_callbacks_passed_per_call(events):
    chat("test-retired-model").invoke("hi", config={"callbacks": [EndOfModelCallbackHandler()]})
    assert [e.kind for e in events] == ["retired"]


@pytest.mark.asyncio
async def test_async(events):
    await chat("test-deprecated-model").ainvoke(
        "hi", config={"callbacks": [EndOfModelCallbackHandler()]}
    )
    assert [e.kind for e in events] == ["deprecated"]


def test_detects_silent_redirect(events):
    chat("some-current-model", served="totally-other-model").invoke(
        "hi", config={"callbacks": [EndOfModelCallbackHandler()]}
    )
    assert [(e.kind, e.served_model) for e in events] == [("redirected", "totally-other-model")]


def test_dated_snapshot_is_not_a_redirect(events):
    chat("some-current-model", served="some-current-model-2026-01-01").invoke(
        "hi", config={"callbacks": [EndOfModelCallbackHandler()]}
    )
    assert events == []


def test_openrouter_base_url_is_detected(events):
    llm = chat("openai/gpt-4o-2024-05-13", base_url="https://openrouter.ai/api/v1")
    llm.invoke("hi", config={"callbacks": [EndOfModelCallbackHandler()]})
    assert events[0].status.provider == "openrouter"
    assert "via OpenRouter" in events[0].message


def test_provider_override(events):
    handler = EndOfModelCallbackHandler(provider="openrouter")
    chat("openai/gpt-4o-2024-05-13", base_url="https://my-proxy.example.com/v1").invoke(
        "hi", config={"callbacks": [handler]}
    )
    assert events[0].status.provider == "openrouter"


def test_framework_provider_names_are_mapped(events):
    handler = EndOfModelCallbackHandler()
    model, provider = handler._model_and_provider(
        None, {"metadata": {"ls_model_name": "test-gemini-soon", "ls_provider": "google_genai"}}
    )
    assert (model, provider) == ("test-gemini-soon", "gemini")


def test_never_raises_on_odd_input(events):
    handler = EndOfModelCallbackHandler()
    import uuid

    rid = uuid.uuid4()
    handler.on_chat_model_start(None, [], run_id=rid)
    handler.on_llm_end(None, run_id=rid)
    handler.on_llm_error(RuntimeError("x"), run_id=uuid.uuid4())
    assert events == []
