"""The runtime guard on every provider's own API host, with real retired models.

``http_client()`` hooks into httpx, not into one SDK, so any SDK built on httpx gets warnings:
OpenAI-compatible APIs through the OpenAI SDK with ``base_url``, and native SDKs that accept
an httpx client.
"""

import json
import warnings

import pytest

import endofmodel

httpx2 = pytest.importorskip("httpx2")
openai = pytest.importorskip("openai")


def _chat(request):
    body = json.loads(request.content or b"{}")
    return httpx2.Response(
        200,
        json={
            "id": "c",
            "object": "chat.completion",
            "created": 0,
            "model": body.get("model", "x"),
            "choices": [
                {
                    "index": 0,
                    "finish_reason": "stop",
                    "message": {"role": "assistant", "content": "hi"},
                }
            ],
        },
    )


# provider, OpenAI-compatible base URL, a model that provider has retired
OPENAI_COMPATIBLE = [
    ("groq", "https://api.groq.com/openai/v1", "llama-3.1-70b-versatile"),
    ("together", "https://api.together.xyz/v1", "allenai/olmo-7b"),
    (
        "fireworks",
        "https://api.fireworks.ai/inference/v1",
        "accounts/fireworks/models/gpt-oss-120b",
    ),
    ("xai", "https://api.x.ai/v1", "grok-3"),
    ("deepseek", "https://api.deepseek.com", "deepseek-chat"),
    ("perplexity", "https://api.perplexity.ai", "llama-3.1-sonar-large-128k-online"),
    ("qwen", "https://dashscope-intl.aliyuncs.com/compatible-mode/v1", "qwen2-72b-instruct"),
    ("mistral", "https://api.mistral.ai/v1", "open-mistral-7b"),
]


@pytest.mark.parametrize("provider, base_url, model", OPENAI_COMPATIBLE)
def test_openai_sdk_on_other_providers(events, provider, base_url, model):
    client = openai.OpenAI(
        api_key="k",
        base_url=base_url,
        max_retries=0,
        http_client=endofmodel.http_client(transport=httpx2.MockTransport(_chat)),
    )
    with pytest.warns(Warning):
        client.chat.completions.create(model=model, messages=[])
    assert events and events[0].status.provider == provider
    assert events[0].kind in ("retired", "redirected")


def test_azure_openai_sdk_reads_the_deployment(events):
    client = openai.AzureOpenAI(
        api_key="k",
        api_version="2024-10-21",
        azure_endpoint="https://myres.openai.azure.com",
        max_retries=0,
        http_client=endofmodel.http_client(transport=httpx2.MockTransport(_chat)),
    )
    with pytest.warns(Warning):
        client.chat.completions.create(model="gpt-35-turbo-0613", messages=[])
    assert [(e.kind, e.status.provider) for e in events] == [("retired", "azure")]


def test_azure_deployment_with_its_own_name_is_left_alone(events):
    client = openai.AzureOpenAI(
        api_key="k",
        api_version="2024-10-21",
        azure_endpoint="https://myres.openai.azure.com",
        max_retries=0,
        http_client=endofmodel.http_client(transport=httpx2.MockTransport(_chat)),
    )
    # Azure answers with the real model name: not a redirect.
    client.chat.completions.create(model="my-prod-deployment", messages=[])
    assert events == []


def test_azure_claude_deployment_name_is_silent(events):
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        status = endofmodel.guard.warn_if_deprecated("azure/claude-prod-1")
    assert status.status is endofmodel.Status.ACTIVE
    assert status.provider == "azure"
    assert events == []


@pytest.mark.parametrize(
    "url, model, provider",
    [
        ("https://api.cohere.com/v2/chat", "command-r-03-2024", "cohere"),
        ("https://api.mistral.ai/v1/chat/completions", "mistral-large-2407", "mistral"),
        ("https://api.ai21.com/studio/v1/chat/completions", "jamba-large-1.5-2024-08", "ai21"),
    ],
)
def test_native_sdk_hosts(events, url, model, provider):
    # Native SDKs (cohere, mistralai, ai21) send the model in the JSON body, like these.
    client = endofmodel.http_client(
        transport=httpx2.MockTransport(lambda r: httpx2.Response(200, json={}))
    )
    with pytest.warns(Warning):
        client.post(url, json={"model": model, "messages": []})
    assert events and events[0].status.provider == provider


def test_shared_id_uses_the_host(events):
    # meta-llama/llama-guard-4-12b: Groq and Together retire it on different dates.
    client = endofmodel.http_client(transport=httpx2.MockTransport(_chat))
    with pytest.warns(Warning):
        client.post(
            "https://api.groq.com/openai/v1/chat/completions",
            json={"model": "meta-llama/llama-guard-4-12b", "messages": []},
        )
    assert events[0].status.provider == "groq"


@pytest.mark.parametrize(
    "label, ours",
    [
        # LiteLLM custom_llm_provider and LangChain ls_provider labels
        ("groq", "groq"),
        ("fireworks_ai", "fireworks"),
        ("fireworks", "fireworks"),
        ("together_ai", "together"),
        ("together", "together"),
        ("cohere_chat", "cohere"),
        ("xai", "xai"),
        ("deepseek", "deepseek"),
        ("perplexity", "perplexity"),
        ("dashscope", "qwen"),
        ("ai21_chat", "ai21"),
        ("mistralai", "mistral"),
        ("azure", "azure"),
        ("azure_ai", "azure"),
        ("azure_openai", "azure"),
    ],
)
def test_framework_provider_labels(label, ours):
    from endofmodel.integrations import provider_name

    assert provider_name(label) == ours


def test_azure_endpoint_url_is_azure():
    from endofmodel.integrations import provider_from_url

    assert provider_from_url("https://myres.openai.azure.com/") == "azure"
    assert provider_from_url("https://api.groq.com/openai/v1") == "groq"


def test_http_client_can_be_plain_httpx():
    httpx = pytest.importorskip("httpx")
    assert type(endofmodel.http_client(library="httpx")) is httpx.Client
    assert type(endofmodel.async_http_client(library="httpx")) is httpx.AsyncClient
    with pytest.raises(ImportError):
        endofmodel.http_client(library="nohttp")


def test_plain_httpx_client_warns(events):
    httpx = pytest.importorskip("httpx")
    client = endofmodel.http_client(
        library="httpx", transport=httpx.MockTransport(lambda r: httpx.Response(200, json={}))
    )
    with pytest.warns(Warning):
        client.post(
            "https://api.groq.com/openai/v1/chat/completions", json={"model": "mixtral-8x7b-32768"}
        )
    assert [(e.kind, e.status.provider) for e in events] == [("retired", "groq")]
