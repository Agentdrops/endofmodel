"""Callbacks for LLM frameworks that don't expose an httpx client to the runtime guard.

Each integration lives in its own module and imports its framework lazily, so the core
package keeps zero dependencies::

    from endofmodel.integrations.litellm import install      # LiteLLM
    from endofmodel.integrations.langchain import EndOfModelCallbackHandler  # LangChain
"""

from __future__ import annotations

import logging
from urllib.parse import urlparse

from ..guard import _AZURE_HOST, _HOST_PROVIDER, check_served_model, warn_if_deprecated
from ..registry import _PROVIDER_ALIASES

logger = logging.getLogger("endofmodel")

# Framework provider names -> registry providers.
_FRAMEWORK_PROVIDERS = {
    "text-completion-openai": "openai",
    "azure_openai": "azure",
    "ai21_chat": "ai21",
    "google_genai": "gemini",
    "google_vertexai": "gemini",
    "google_anthropic_vertex": "anthropic",
}


def provider_name(name: str | None) -> str | None:
    """Map a framework's provider label (``"google_genai"``, ``"vertex_ai"``...) to ours."""
    if not name:
        return None
    name = name.lower()
    return _FRAMEWORK_PROVIDERS.get(name) or _PROVIDER_ALIASES.get(name) or name


def provider_from_url(url: str | None) -> str | None:
    """``"https://openrouter.ai/api/v1"`` -> ``"openrouter"``; unknown hosts -> None."""
    if not url or not isinstance(url, str):
        return None
    try:
        host = urlparse(url).hostname or ""
    except ValueError:
        return None
    return "azure" if _AZURE_HOST.fullmatch(host) else _HOST_PROVIDER.get(host)


def report_request(model: str | None, provider: str | None) -> None:
    """Warn about a deprecated/retired model. Never raises (except a Warning the user
    turned into an error on purpose)."""
    if not model or not isinstance(model, str):
        return
    try:
        warn_if_deprecated(model, provider)
    except Warning:
        raise
    except Exception:
        logger.debug("endofmodel: request callback failed", exc_info=True)


def report_response(requested: str | None, served: str | None, provider: str | None) -> None:
    """Warn if a different model answered than the one requested. Never raises."""
    if not requested or not served or not isinstance(served, str):
        return
    try:
        check_served_model(requested, served, provider)
    except Warning:
        raise
    except Exception:
        logger.debug("endofmodel: response callback failed", exc_info=True)
