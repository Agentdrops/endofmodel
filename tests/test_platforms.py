"""Cloud platform model IDs: Amazon Bedrock (own retirement schedule) and Vertex AI."""

from datetime import date

import httpx
import pytest

import endofmodel
from endofmodel import Status, check
from endofmodel.platforms import bedrock_author, bedrock_id
from endofmodel.registry import normalize
from endofmodel.scan import scan

TODAY = date(2026, 12, 9)
HAIKU3 = "anthropic.claude-3-haiku-20240307-v1:0"
SONNET45 = "anthropic.claude-sonnet-4-5-20250929-v1:0"


@pytest.mark.parametrize(
    "model, expected",
    [
        (HAIKU3, HAIKU3),
        ("ANTHROPIC.CLAUDE-3-HAIKU-20240307-V1:0", HAIKU3),
        ("us." + HAIKU3, HAIKU3),
        ("us-gov." + HAIKU3, HAIKU3),
        (
            "global.anthropic.claude-sonnet-4-5-20250929-v1:0",
            "anthropic.claude-sonnet-4-5-20250929-v1:0",
        ),
        ("apac." + HAIKU3, HAIKU3),
        (HAIKU3 + ":200k", HAIKU3),  # context-window variant
        ("cohere.command-light-text-v14:7:4k", "cohere.command-light-text-v14:7"),
        ("arn:aws:bedrock:us-east-1::foundation-model/" + HAIKU3, HAIKU3),
        ("arn:aws:bedrock:us-east-1:123456789012:inference-profile/eu." + HAIKU3, HAIKU3),
        ("arn:aws-us-gov:bedrock:us-gov-west-1::foundation-model/" + HAIKU3, HAIKU3),
        ("bedrock/" + HAIKU3, HAIKU3),
        ("bedrock/converse/us." + HAIKU3, HAIKU3),
        ("bedrock/chat_completions/us-gov-west-1/openai.gpt-oss-20b-1:0", "openai.gpt-oss-20b-1:0"),
        ("zai.glm-4.7", "zai.glm-4.7"),
        ("anthropic.claude-opus-5-5", "anthropic.claude-opus-5-5"),  # dateless, no version
        # forms from Anthropic's, AWS's and LiteLLM's docs
        ("us.anthropic.claude-opus-4-6-v1", "anthropic.claude-opus-4-6-v1"),
        ("ca.anthropic.claude-haiku-5-5", "anthropic.claude-haiku-5-5"),
        ("in.anthropic.claude-opus-5", "anthropic.claude-opus-5"),
        ("jp.anthropic.claude-haiku-5-5", "anthropic.claude-haiku-5-5"),
        ("au.anthropic.claude-opus-5-5", "anthropic.claude-opus-5-5"),
        ("bedrock/mantle/anthropic.claude-sonnet-5", "anthropic.claude-sonnet-5"),
        ("bedrock_mantle/openai.gpt-oss-120b", "openai.gpt-oss-120b"),
        ("bedrock/us-east-1/" + HAIKU3, HAIKU3),
        ("bedrock/invoke/" + HAIKU3, HAIKU3),
        ("bedrock/global.xai.grok-4.6", "xai.grok-4.6"),
        (
            "anthropic.claude-3-5-sonnet-20241022-v2:0:51k",
            "anthropic.claude-3-5-sonnet-20241022-v2:0",
        ),
        # not Bedrock model IDs
        ("arn:aws:bedrock:us-east-1:123:application-inference-profile/abc123", None),
        ("arn:aws:bedrock:us-east-1:123:provisioned-model/abc123", None),
        ("claude-3-haiku-20240307", None),
        ("gpt-4.1", None),
        ("example.com", None),
        ("anthropic/claude-opus-4.5", None),
    ],
)
def test_bedrock_id(model, expected):
    assert bedrock_id(model) == expected


@pytest.mark.parametrize(
    "base, author",
    [
        ("anthropic.claude-3-5-sonnet-20241022-v2:0", ("anthropic", "claude-3-5-sonnet-20241022")),
        ("anthropic.claude-opus-5-5", ("anthropic", "claude-opus-5-5")),
        ("anthropic.claude-v2:1", ("anthropic", "claude-2.1")),
        ("anthropic.claude-instant-v1", ("anthropic", "claude-instant-1.2")),
        ("openai.gpt-oss-120b-1:0", ("openai", "gpt-oss-120b")),
        ("meta.llama3-70b-instruct-v1:0", (None, None)),  # author schedule not tracked
    ],
)
def test_bedrock_author(base, author):
    assert bedrock_author(base) == author


def test_bedrock_uses_bedrocks_own_dates():
    # Anthropic retired Sonnet 4.5 on 2026-11-30; Bedrock serves it until 2027-04-08.
    assert check("claude-sonnet-4-5-20250929", today=TODAY).status is Status.RETIRED
    s = check("us.anthropic.claude-sonnet-4-5-20250929-v1:0", today=TODAY)
    assert s.status is Status.DEPRECATED and s.provider == "bedrock"
    assert s.retires_on == date(2027, 4, 8)
    assert s.replacement == "claude-sonnet-5-5"  # Bedrock publishes none: the author's
    assert "bedrock" in s.describe()


def test_bedrock_retired_and_variants():
    for model in (HAIKU3, "us." + HAIKU3, HAIKU3 + ":200k", "bedrock/converse/" + HAIKU3):
        s = check(model, today=TODAY)
        assert s.status is Status.RETIRED and s.retires_on == date(2026, 9, 10), model
    assert check("cohere.command-r-plus-v1:0", today=TODAY).status is Status.RETIRED
    assert check("deepseek.v3.1", today=TODAY).status is Status.DEPRECATED  # bedrock-mantle ID


def test_bedrock_active_claude_is_active():
    assert check("global.anthropic.claude-opus-5-5", today=TODAY).status is Status.ACTIVE
    assert check("anthropic.claude-haiku-4-5-20251001-v1:0", today=TODAY).status is Status.ACTIVE


def test_bedrock_author_retired_but_no_bedrock_record_is_unknown():
    # Anthropic retired Claude 2.1, but Bedrock dates its own retirements: don't fail on
    # Anthropic's date, and don't call it healthy either.
    s = check("anthropic.claude-v2:1", today=TODAY)
    assert s.status is Status.UNKNOWN and s.provider == "bedrock"
    assert "claude-2.1" in s.describe() and "2025-07-21" in s.describe()


def test_bedrock_claude_typo_is_unknown():
    s = check("us.anthropic.claude-opuss-5-5", today=TODAY)
    assert s.status is Status.UNKNOWN and s.provider == "bedrock"


def test_bedrock_untracked_vendor_is_active():
    assert check("amazon.nova-pro-v1:0", today=TODAY).status is Status.ACTIVE


@pytest.mark.parametrize(
    "model, expected",
    [
        ("claude-sonnet-4-5@20250929", ("claude-sonnet-4-5-20250929", None)),
        ("vertex_ai/claude-3-opus@20240229", ("claude-3-opus-20240229", None)),
        ("vertex_ai/gemini-2.0-flash", ("gemini-2.0-flash", "gemini")),
        ("mistral-large@latest", ("mistral-large", None)),
        (
            "projects/p/locations/us-east5/publishers/anthropic/models/claude-3-opus@20240229",
            ("claude-3-opus-20240229", "anthropic"),
        ),
        ("publishers/google/models/gemini-2.0-flash-001", ("gemini-2.0-flash-001", "gemini")),
        ("anthropic/claude-x@20250101", ("claude-x-20250101", "anthropic")),
    ],
)
def test_vertex_normalize(model, expected):
    assert normalize(model) == expected


def test_vertex_uses_googles_own_dates():
    # Google's partner-model deprecations page: Claude 3 Haiku shut down 2026-08-23 on
    # Vertex, four months after Anthropic's API (2026-04-20).
    s = check("claude-3-haiku@20240307", today=date(2026, 6, 1))
    assert s.status is Status.DEPRECATED and s.provider == "vertex"
    assert s.retires_on == date(2026, 8, 23)
    assert s.replacement  # borrowed from Anthropic: Google publishes none
    assert check("claude-3-haiku-20240307", today=date(2026, 6, 1)).status is Status.RETIRED
    s = check("claude-3-opus@20240229", today=TODAY)
    assert s.status is Status.RETIRED and s.provider == "vertex"
    assert check("claude-3-5-sonnet-v2@20241022", today=TODAY).status is Status.RETIRED
    assert check("vertex_ai/claude-3-7-sonnet@20250219", today=TODAY).status is Status.RETIRED


def test_vertex_data_never_answers_for_anthropic_api_ids():
    # Same ID on both: the bare ID is Anthropic's, and gets Anthropic's dates.
    s = check("claude-3-haiku-20240307", today=TODAY)
    assert s.provider == "anthropic" and s.retires_on == date(2026, 4, 20)


def test_vertex_author_retired_but_no_vertex_record_is_unknown():
    # Anthropic retired Claude Opus 4.1 on 2026-08-05; Google lists no shutdown for it and
    # still serves it. It must not fail a Vertex build as "retired".
    s = check("claude-opus-4-1@20250805", today=TODAY)
    assert s.status is Status.UNKNOWN and s.provider == "vertex"
    assert "Google Vertex AI sets its own dates" in s.note
    assert check("claude-opus-4-1-20250805", today=TODAY).status is Status.RETIRED


def test_vertex_active_and_typo():
    assert check("claude-opus-5-5", "vertex", today=TODAY).status is Status.ACTIVE
    assert check("claude-haiku-5-5@default", today=TODAY).status is Status.ACTIVE
    assert check("vertex_ai/claude-opuss-5-5", today=TODAY).status is Status.UNKNOWN


def test_scan_finds_platform_ids(tmp_path_factory):
    root = tmp_path_factory.mktemp("src")
    (root / "app.py").write_text(
        'A = "us.anthropic.claude-3-haiku-20240307-v1:0"\n'
        'B = "arn:aws:bedrock:us-east-1::foundation-model/cohere.command-r-v1:0"\n'
        'C = "claude-3-opus@20240229"\n'
        'D = "anthropic.claude-v2:1"\n'
        'E = "global.anthropic.claude-opus-5-5"\n'
        'F = "us.anthropic.claude-sonnet-4-5-20250929-v1:0"\n'
    )
    (root / "config.yaml").write_text(f"model: bedrock/converse/eu.{HAIKU3}:200k\n")
    got = {(f.path, f.line): f.status.status for f in scan(root, today=TODAY)}
    assert got == {
        ("app.py", 1): Status.RETIRED,
        ("app.py", 2): Status.RETIRED,
        ("app.py", 3): Status.RETIRED,
        ("app.py", 4): Status.UNKNOWN,
        ("app.py", 6): Status.DEPRECATED,
        ("config.yaml", 1): Status.RETIRED,
    }


def test_guard_reads_bedrock_model_from_url(events):
    def ok(request):
        return httpx.Response(200, json={"model": "claude-3-haiku-20240307"})

    client = endofmodel.http_client(transport=httpx.MockTransport(ok))
    url = "https://bedrock-runtime.us-east-1.amazonaws.com/model/us.anthropic.claude-3-haiku-20240307-v1%3A0/invoke"
    with pytest.warns(endofmodel.RetiredModelWarning):
        client.post(url, json={"messages": []})
    # Bedrock answering with the bare Claude ID is not a redirect.
    assert [e.kind for e in events] == ["retired"]


def test_guard_reads_vertex_publisher_path(events):
    def ok(request):
        return httpx.Response(200, json={"model": "claude-3-opus-20240229"})

    client = endofmodel.http_client(transport=httpx.MockTransport(ok))
    url = (
        "https://us-east5-aiplatform.googleapis.com/v1/projects/p/locations/us-east5/"
        "publishers/anthropic/models/claude-3-opus@20240229:rawPredict"
    )
    with pytest.warns(endofmodel.RetiredModelWarning):
        client.post(url, json={"messages": []})
    assert [e.kind for e in events] == ["retired"]
    assert events[0].status.provider == "vertex"


@pytest.mark.parametrize(
    "url, model, provider",
    [
        # AWS endpoint rules: FIPS, dual-stack, China partition
        (
            "https://bedrock-runtime-fips.us-gov-west-1.amazonaws.com/model/"
            "anthropic.claude-3-haiku-20240307-v1%3A0/converse",
            HAIKU3,
            "bedrock",
        ),
        (
            "https://bedrock-runtime.us-east-1.api.aws/model/us.anthropic.claude-opus-4-6-v1/invoke",
            "us.anthropic.claude-opus-4-6-v1",
            "bedrock",
        ),
        (
            "https://bedrock-runtime.cn-north-1.amazonaws.com.cn/model/"
            "anthropic.claude-3-haiku-20240307-v1%3A0/invoke-with-response-stream",
            HAIKU3,
            "bedrock",
        ),
        # Vertex multi-region and regional hosts
        (
            "https://aiplatform.us.rep.googleapis.com/v1/projects/p/locations/us/"
            "publishers/anthropic/models/claude-opus-5-5:streamRawPredict",
            "publishers/anthropic/models/claude-opus-5-5",
            "vertex",
        ),
        (
            "https://us-east5-aiplatform.googleapis.com/v1/projects/p/locations/us-east5/"
            "publishers/anthropic/models/claude-3-opus@20240229:rawPredict",
            "publishers/anthropic/models/claude-3-opus@20240229",
            "vertex",
        ),
    ],
)
def test_guard_platform_urls(url, model, provider):
    import httpx

    from endofmodel.guard import model_from_request

    got = model_from_request(httpx.Request("POST", url))
    assert got[:2] == (model, provider)


@pytest.mark.parametrize(
    "url",
    [
        "https://bedrock-runtime.us-east-1.amazonaws.com/openai/v1/chat/completions",
        "https://bedrock-mantle.us-east-1.api.aws/anthropic/v1/messages",
    ],
)
def test_guard_bedrock_openai_and_messages_paths_read_body(url):
    import httpx

    from endofmodel.guard import model_from_request

    req = httpx.Request("POST", url, json={"model": "us." + HAIKU3})
    assert model_from_request(req)[:2] == ("us." + HAIKU3, "bedrock")


def test_guard_claude_on_google_cloud_anthropic_managed():
    import httpx

    from endofmodel.guard import model_from_request

    url = "https://claude.googleapis.com/v1/projects/p/locations/global/workspaces/w/invoke/v1/messages"
    req = httpx.Request("POST", url, json={"model": "claude-3-haiku-20240307"})
    assert model_from_request(req)[:2] == ("claude-3-haiku-20240307", "anthropic")


def test_gemini_on_vertex_uses_googles_vertex_dates():
    # Google's model versions page: gemini-2.5-pro retires 2026-10-20 on Vertex; the Gemini
    # API's own page says 2026-12-01.
    s = check("vertex_ai/gemini-2.5-pro", today=date(2026, 10, 1))
    assert s.provider == "vertex" and s.retires_on == date(2026, 10, 20)
    assert s.replacement == "gemini-3.8-flash"
    assert check("gemini-2.5-pro", today=date(2026, 10, 1)).provider == "gemini"
    for model in ("vertex_ai/gemini-1.5-pro-002", "imagegeneration@006", "vertex_ai/text-bison"):
        assert check(model, today=TODAY).status is Status.RETIRED, model
    assert check("text-embedding-005@latest", today=TODAY).status is Status.DEPRECATED


def test_azure_uses_azures_own_dates():
    # Microsoft's schedule: gpt-4o 2024-05-13 runs on most Azure offers until 2027-01-14,
    # though OpenAI's own API retired it on 2026-10-23.
    s = check("azure/gpt-4o-2024-05-13", today=TODAY)
    assert s.provider == "azure" and s.status is Status.DEPRECATED
    assert s.retires_on == date(2027, 1, 14)
    assert check("gpt-4o-2024-05-13", today=TODAY).status is Status.RETIRED
    assert check("azure/gpt-35-turbo-0613", today=TODAY).status is Status.RETIRED
    # A deployment name that isn't a model name says nothing about the model.
    assert check("azure/my-prod-deployment", today=TODAY).status is Status.ACTIVE
    s = check("azure/claude-prod-1", today=TODAY)
    assert s.status is Status.ACTIVE and s.provider == "azure"


def test_azure_known_author_retired_but_no_azure_record_is_unknown():
    assert check("claude-2.1", today=TODAY).status is Status.RETIRED
    s = check("azure/claude-2.1", today=TODAY)
    assert s.status is Status.UNKNOWN and s.provider == "azure"
    assert "anthropic retired claude-2.1" in s.describe()
    assert "2025-07-21" in s.describe()


def test_azure_guard_reads_deployment_from_url():
    from endofmodel.guard import model_from_request

    url = (
        "https://myres.openai.azure.com/openai/deployments/gpt-35-turbo-0613/chat/completions"
        "?api-version=2024-10-21"
    )
    assert model_from_request(httpx.Request("POST", url, json={}))[:2] == (
        "gpt-35-turbo-0613",
        "azure",
    )


@pytest.mark.parametrize(
    "model, provider, status",
    [
        ("groq/llama-3.1-70b-versatile", "groq", Status.RETIRED),
        ("mixtral-8x7b-32768", "groq", Status.RETIRED),
        ("fireworks_ai/accounts/fireworks/models/gpt-oss-120b", "fireworks", Status.RETIRED),
        ("rerank-english-v2.0", "cohere", Status.RETIRED),
        ("cohere/command-r-03-2024", "cohere", Status.DEPRECATED),
        ("mistral/mistral-large-2407", "mistral", Status.RETIRED),
        ("xai/grok-3", "xai", Status.REDIRECTED),
    ],
)
def test_more_providers(model, provider, status):
    s = check(model, today=TODAY)
    assert (s.provider, s.status) == (provider, status)


def test_xai_retired_slugs_redirect():
    s = check("grok-code-fast-1", today=TODAY)
    assert s.status is Status.REDIRECTED and s.redirects_to == "grok-build-0.1"


def test_scan_ignores_plain_word_model_ids(tmp_path_factory):
    root = tmp_path_factory.mktemp("words")
    (root / "ci.yaml").write_text("steps:\n  - command: summarize\n")
    (root / "app.py").write_text('cfg = {"command": "summarize"}\nM = "command-light"\n')
    found = [f.status.model for f in scan(root, today=TODAY)]
    assert found == ["command-light"]


def test_id_two_hosts_schedule_differently_needs_the_host():
    m = "meta-llama/llama-guard-4-12b"
    groq, together = check("groq/" + m, today=TODAY), check("together_ai/" + m, today=TODAY)
    assert (groq.provider, together.provider) == ("groq", "together")
    assert groq.retires_on != together.retires_on
    # Without the host it's ambiguous while either still serves it (Groq retired it
    # 2026-03-05, Together 2026-08-25)...
    assert check(m, today=date(2026, 6, 1)).provider is None
    # ...but once both have shut it down it's retired either way, since the later day.
    late = check(m, today=TODAY)
    assert (late.status, late.provider, str(late.retires_on)) == (
        Status.RETIRED,
        "together",
        "2026-08-25",
    )


@pytest.mark.parametrize(
    "model, provider, status",
    [
        ("deepseek-chat", "deepseek", Status.RETIRED),
        ("deepseek/deepseek-reasoner", "deepseek", Status.RETIRED),
        ("llama-3.1-sonar-large-128k-online", "perplexity", Status.RETIRED),
        ("qwen2-72b-instruct", "qwen", Status.RETIRED),
        ("jamba-large-1.5-2024-08", "ai21", Status.RETIRED),
    ],
)
def test_newest_providers(model, provider, status):
    s = check(model, today=TODAY)
    assert (s.provider, s.status) == (provider, status)


def test_host_ids_with_an_author_prefix():
    # Groq's API ID is "qwen/qwen3-32b": the "qwen/" is part of Groq's ID, not a provider.
    s = check("qwen/qwen3-32b", "groq", today=TODAY)
    assert s.provider == "groq" and s.status is Status.RETIRED


@pytest.mark.parametrize("name", ["claude-prod-1", "claude-eu", "gpt-prod", "mistral-prod"])
def test_azure_custom_deployment_names_are_not_typos(name):
    # A deployment can be called anything; only names that are real model IDs are checked.
    s = check(f"azure/{name}", today=TODAY)
    assert (s.provider, s.status) == ("azure", Status.ACTIVE)


def test_azure_deployment_named_after_a_model_is_still_checked():
    assert check("azure/claude-sonnet-4-5", today=TODAY).status is not Status.ACTIVE
    assert check("azure/gpt-35-turbo-0613", today=TODAY).status is Status.RETIRED


def test_retirement_is_per_platform():
    # OpenAI retires gpt-5 on its API on 2026-12-11; OpenRouter keeps serving it through
    # Azure, and Azure has its own date. Each platform only gets its own schedule.
    # OpenRouter's own date is rewritten by the daily sync, so it isn't fixed here.
    day = date(2026, 12, 12)
    assert check("gpt-5", "openai", today=day).status is Status.RETIRED
    on_openrouter = check("openai/gpt-5", "openrouter", today=day)
    assert on_openrouter.status is not Status.RETIRED
    assert on_openrouter.retires_on != date(2026, 12, 11)
    assert check("gpt-5", "azure", today=day).retires_on == date(2027, 2, 9)
    # Every OpenRouter provider leaves o3 that day, so OpenRouter retires it too.
    assert check("openai/o3", "openrouter", today=day).status is Status.RETIRED


def test_undated_retirement_note_is_shown():
    # Moonshot gives only "by the end of December 2026": no date, but users are told.
    s = check("kimi-k2.6", "moonshot", today=date(2026, 12, 10))
    assert s.status is Status.DEPRECATED and s.retires_on is None
    assert "end of December 2026" in s.note
    assert "no exact retirement date yet: Moonshot plans" in s.describe()
