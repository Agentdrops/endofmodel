"""Model IDs as cloud platforms write them, mapped back to a canonical form.

Amazon Bedrock
    ``vendor.model`` base IDs (``anthropic.claude-3-5-sonnet-20241022-v2:0``,
    ``openai.gpt-oss-120b-1:0``, ``zai.glm-4.7``), with an optional context-window variant
    (``...-v1:0:200k``), a cross-region inference profile prefix (``us.``, ``eu.``,
    ``global.``...), a full ARN (``arn:aws:bedrock:us-east-1::foundation-model/...``,
    ``arn:aws:bedrock:us-east-1:123456789012:inference-profile/us.anthropic...``), or a
    LiteLLM route (``bedrock/converse/us.anthropic...``). Bedrock sets its **own** retirement
    dates, which can differ from the model author's, so Bedrock IDs are looked up in the
    ``bedrock`` registry first. See ``core.check``.

Google Vertex AI
    ``claude-sonnet-4-5@20250929`` / ``mistral-large@2407`` (version after ``@``) and
    ``projects/P/locations/L/publishers/anthropic/models/...`` resource paths. These map to
    the author's own ID (``claude-sonnet-4-5-20250929``); see ``registry.normalize``.

Not covered: Azure deployment names, Bedrock application inference profiles, provisioned and
custom models. Those are names the user chose, not model IDs.
"""

from __future__ import annotations

import re

BEDROCK = "bedrock"
VERTEX = "vertex"
AZURE = "azure"
# Platforms that run their own retirement schedule for other authors' models. Their data is
# only consulted for IDs written the platform's way, never as a fallback for a bare model ID.
PLATFORMS = frozenset({BEDROCK, VERTEX, AZURE})

# Bedrock model vendors (the part before the first dot). Only these make an ID a Bedrock ID,
# so ordinary dotted strings aren't mistaken for one.
BEDROCK_VENDORS = {
    "ai21": None,
    "amazon": None,
    "anthropic": "anthropic",
    "cohere": None,
    "deepseek": None,
    "google": None,  # Gemma on Bedrock: not the Gemini API's schedule
    "luma": None,
    "meta": None,
    "minimax": None,
    "mistral": "mistral",
    "moonshot": "moonshot",
    "moonshotai": "moonshot",
    "nvidia": None,
    "openai": "openai",
    "qwen": None,
    "stability": None,
    "twelvelabs": None,
    "writer": None,
    "xai": None,
    "zai": "zai",
}  # vendor -> endofmodel provider holding the author's own schedule, if we track one

# Cross-region inference profile prefixes: geographic, government and global.
BEDROCK_PROFILE_PREFIXES = ("us-gov", "us", "ca", "eu", "apac", "jp", "au", "in", "global")

# LiteLLM path segments between "bedrock/" and the model ID.
_LITELLM_ROUTES = {
    "converse",
    "invoke",
    "chat_completions",
    "converse_like",
    "llama",
    "deepseek_r1",
    "qwen2",
    "qwen3",
    "moonshot",
    "mantle",
    "openai",
    "async_invoke",
}
_AWS_REGION = re.compile(r"[a-z]{2}(?:-gov)?-[a-z]+-\d+")
_ARN = re.compile(
    r"arn:aws[a-z-]*:bedrock:[a-z0-9-]*:\d*:(?P<kind>[a-z-]+)/(?P<id>.+)", re.IGNORECASE
)
_ARN_KINDS = {"foundation-model", "inference-profile"}
_PROFILES = "|".join(BEDROCK_PROFILE_PREFIXES)
_PROFILE = re.compile(rf"(?:{_PROFILES})\.")
_VENDOR = re.compile(r"(?P<vendor>{})\.[a-z0-9]".format("|".join(BEDROCK_VENDORS)))
_CONTEXT_VARIANT = re.compile(r"(?P<base>.*:\d+):\d+k?")  # "...-v1:0:200k" -> "...-v1:0"
_BEDROCK_VERSION = re.compile(r"-v\d+(?::\d+)?$")  # "-v1:0", "-v2:0", "-v1"
_OPENAI_VERSION = re.compile(r"-\d+:\d+$")  # "openai.gpt-oss-120b-1:0"

# Bedrock's own names for Claude models that had no dated ID.
_LEGACY_CLAUDE = {
    "claude-v2": "claude-2.0",
    "claude-v2:1": "claude-2.1",
    "claude-instant-v1": "claude-instant-1.2",
}

# Scan regexes: what may precede a Bedrock ID, and the shape of a Claude ID on Bedrock (so one
# missing from the data is still found, and checked against Anthropic's lists).
SCAN_PREFIX = (
    r"(?:arn:aws[a-z-]*:bedrock:[a-z0-9-]*:\d*:(?:foundation-model|inference-profile)/)?"
    rf"(?:(?:{_PROFILES})\.)?"
)
SCAN_ID_PATTERNS = (r"anthropic\.claude-[a-z0-9]+(?:[-.][a-z0-9]+)*(?::\d+)*",)


def bedrock_id(model: str) -> str | None:
    """The canonical Bedrock base model ID in ``model``, or ``None`` if it isn't one.

    >>> bedrock_id("arn:aws:bedrock:us-east-1:123:inference-profile/us.meta.llama3-8b-v1:0")
    'meta.llama3-8b-v1:0'
    >>> bedrock_id("bedrock/converse/global.amazon.nova-pro-v1:0:300k")
    'amazon.nova-pro-v1:0'
    """
    s = model.strip().lower()
    if s.startswith(("bedrock/", "bedrock_mantle/")):
        parts = s.split("/")[1:]
        while len(parts) > 1 and (parts[0] in _LITELLM_ROUTES or _AWS_REGION.fullmatch(parts[0])):
            parts.pop(0)
        s = "/".join(parts)
    arn = _ARN.fullmatch(s)
    if arn:
        if arn["kind"] not in _ARN_KINDS:
            return None  # application inference profile, provisioned or custom model
        s = arn["id"]
    profile = _PROFILE.match(s)
    if profile and _VENDOR.match(s, profile.end()):
        s = s[profile.end() :]
    if not _VENDOR.match(s) or "/" in s:
        return None
    variant = _CONTEXT_VARIANT.fullmatch(s)
    return variant["base"] if variant else s


def bedrock_author(base_id: str) -> tuple:
    """``(provider, model_id)`` of the author's own model for a Bedrock base ID, when
    endofmodel tracks that author: ``anthropic.claude-3-5-sonnet-20241022-v2:0`` ->
    ``("anthropic", "claude-3-5-sonnet-20241022")``. ``(None, None)`` otherwise."""
    vendor, rest = base_id.split(".", 1)
    provider = BEDROCK_VENDORS.get(vendor)
    if provider is None:
        return None, None
    if vendor == "anthropic" and rest in _LEGACY_CLAUDE:
        return provider, _LEGACY_CLAUDE[rest]
    rest = _BEDROCK_VERSION.sub("", rest)
    if vendor == "openai":
        rest = _OPENAI_VERSION.sub("", rest)
    return provider, rest


# --------------------------------------------------------------------------- Vertex AI

_VERTEX_PATH = re.compile(
    r"(?:projects/[^/]+/locations/[^/]+/)?publishers/(?P<publisher>[^/]+)/models/(?P<model>[^/:]+)"
)
VERTEX_PUBLISHERS = {"google": "gemini", "anthropic": "anthropic", "mistralai": "mistral"}
# Vertex IDs that aren't the author's own ID for the same model.
_VERTEX_AUTHOR_IDS = {
    "claude-3-5-sonnet-v2-20241022": "claude-3-5-sonnet-20241022",
    "claude-3-5-sonnet-v2": "claude-3-5-sonnet-20241022",
}


def vertex_model(name: str) -> tuple:
    """``(model, provider_hint)`` for a Vertex AI resource path or ``model@version`` ID;
    ``(name, None)`` when it is neither. ``name`` must already be lower-case."""
    hint = None
    path = _VERTEX_PATH.fullmatch(name)
    if path:
        name, hint = path["model"], VERTEX_PUBLISHERS.get(path["publisher"])
    if "@" in name:
        base, version = name.split("@", 1)
        name = base if version in ("latest", "default", "") else f"{base}-{version}"
    return name, hint


def _vertex_author(name: str) -> str | None:
    if name.startswith("claude-"):
        return "anthropic"
    if name.startswith("gemini-"):
        return "gemini"
    if name.startswith(("mistral", "codestral")):
        return "mistral"
    return None


def vertex_id(model: str, provider: str | None = None) -> tuple | None:
    """``(vertex_model_id, author_provider, author_model_id)`` if ``model`` is written the
    Vertex AI way (``model@version``, a ``publishers/.../models/...`` path, a ``vertex_ai/``
    prefix, or ``provider="vertex"``); ``None`` otherwise.

    >>> vertex_id("claude-3-5-sonnet-v2@20241022")
    ('claude-3-5-sonnet-v2-20241022', 'anthropic', 'claude-3-5-sonnet-20241022')
    >>> vertex_id("claude-3-5-sonnet-20241022") is None
    True
    """
    s = model.strip().lower()
    is_vertex = (provider or "").lower() in (VERTEX, "vertex_ai")
    if s.startswith(("vertex_ai/", "vertex/")):
        s, is_vertex = s.split("/", 1)[1], True
    path = _VERTEX_PATH.fullmatch(s)
    if not (is_vertex or path or "@" in s):
        return None
    if "/" in s and not path:
        return None
    name, hint = vertex_model(s)
    if not name:
        return None
    return name, hint or _vertex_author(name), _VERTEX_AUTHOR_IDS.get(name, name)


# --------------------------------------------------------------------------- Azure

# Microsoft Foundry / Azure OpenAI: its own retirement schedule (learn.microsoft.com model
# retirement schedule), which differs from the author's. Azure spells a few models its own way.
_AZURE_AUTHOR_IDS = {"gpt-35-turbo": "gpt-3.5-turbo", "gpt-35-turbo-16k": "gpt-3.5-turbo-16k"}
_OPENAI_SHAPE = re.compile(
    r"(gpt-|o\d|chatgpt|codex|text-embedding|dall-e|whisper|tts|davinci|babbage|computer-use|sora)"
)


def _azure_author(name: str) -> tuple:
    base = name
    for azure_name, openai_name in _AZURE_AUTHOR_IDS.items():
        if name == azure_name or name.startswith(azure_name + "-"):
            base = openai_name + name[len(azure_name) :]
            break
    if _OPENAI_SHAPE.match(base):
        return "openai", base
    if base.startswith("claude-"):
        return "anthropic", base
    if base.startswith(("mistral", "codestral", "ministral", "magistral", "devstral")):
        return "mistral", base
    if base.startswith("grok-"):
        return "xai", base
    return None, None


def azure_id(model: str, provider: str | None = None) -> tuple | None:
    """``(azure_model_id, author_provider, author_model_id)`` for a model called through Azure
    (``azure/...``, ``azure_ai/...`` or ``provider="azure"``); ``None`` otherwise.

    Azure calls models by deployment names you choose. A deployment named after its model
    (``azure/gpt-4o-2024-08-06``) is checked against Azure's schedule; any other name says
    nothing about the model and is left alone.

    >>> azure_id("azure/gpt-35-turbo-0613")
    ('gpt-35-turbo-0613', 'openai', 'gpt-3.5-turbo-0613')
    >>> azure_id("gpt-4o") is None
    True
    """
    s = model.strip().lower()
    is_azure = (provider or "").lower() in (AZURE, "azure_ai")
    if s.startswith(("azure/", "azure_ai/")):
        s, is_azure = s.split("/", 1)[1], True
    if not is_azure or not s or "/" in s:
        return None
    return (s, *_azure_author(s))
