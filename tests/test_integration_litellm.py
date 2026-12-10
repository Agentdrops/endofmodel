import os

import pytest

os.environ.setdefault("LITELLM_LOCAL_MODEL_COST_MAP", "True")  # no network on import
litellm = pytest.importorskip("litellm")

from endofmodel.integrations.litellm import EndOfModelLiteLLM, install  # noqa: E402

MSG = [{"role": "user", "content": "hi"}]


@pytest.fixture
def callback():
    saved = litellm.callbacks
    litellm.callbacks = []
    cb = install()
    yield cb
    litellm.callbacks = saved


def test_install_is_idempotent(callback):
    assert install() is callback
    assert sum(isinstance(c, EndOfModelLiteLLM) for c in litellm.callbacks) == 1


def test_warns_before_the_call(callback, events):
    litellm.completion(model="openai/test-deprecated-model", messages=MSG, mock_response="ok")
    assert [(e.kind, e.model, e.status.provider) for e in events] == [
        ("deprecated", "test-deprecated-model", "openai")
    ]


@pytest.mark.asyncio
async def test_async_calls_are_covered(callback, events):
    await litellm.acompletion(model="openai/test-retired-model", messages=MSG, mock_response="ok")
    assert [e.kind for e in events] == ["retired"]


def test_current_model_is_silent(callback, events):
    litellm.completion(model="openai/some-current-model", messages=MSG, mock_response="ok")
    assert events == []


def test_openrouter_routing_uses_openrouter_schedule(events):
    cb = EndOfModelLiteLLM()
    kwargs = {
        "model": "openai/gpt-4o-2024-05-13",
        "litellm_params": {"custom_llm_provider": "openrouter"},
    }
    cb.log_pre_api_call("openai/gpt-4o-2024-05-13", MSG, kwargs)
    assert events and events[0].status.provider == "openrouter"


def test_detects_silent_redirect(events):
    cb = EndOfModelLiteLLM()
    kwargs = {"model": "test-deprecated-model", "litellm_params": {"custom_llm_provider": "openai"}}

    class Resp:
        model = "totally-other-model"

    cb.log_success_event(kwargs, Resp(), None, None)
    assert [e.kind for e in events] == ["redirected"]
    assert events[0].served_model == "totally-other-model"


def test_routing_prefix_is_not_a_redirect(events):
    cb = EndOfModelLiteLLM()
    kwargs = {"model": "openai/gpt-6-luna", "litellm_params": {"custom_llm_provider": "openrouter"}}
    cb.log_success_event(kwargs, {"model": "gpt-6-luna"}, None, None)
    assert events == []


def test_streaming_skips_redirect_check(events):
    cb = EndOfModelLiteLLM()
    cb.log_success_event({"model": "x", "stream": True}, {"model": "y"}, None, None)
    assert events == []


def test_never_raises_on_odd_input(events):
    cb = EndOfModelLiteLLM()
    cb.log_pre_api_call(None, None, {})
    cb.log_success_event({}, None, None, None)
    assert events == []
