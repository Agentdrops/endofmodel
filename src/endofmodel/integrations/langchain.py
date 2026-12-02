"""LangChain integration: warn about deprecated, retired and silently redirected models.

::

    from langchain_openai import ChatOpenAI
    from endofmodel.integrations.langchain import EndOfModelCallbackHandler

    llm = ChatOpenAI(model="gpt-5-mini", callbacks=[EndOfModelCallbackHandler()])
    llm.invoke("Hi")
    # DeprecatedModelWarning: endofmodel: gpt-5-mini (openai) is deprecated ...

    # or for one call / a whole chain:
    chain.invoke(inputs, config={"callbacks": [EndOfModelCallbackHandler()]})

Works with any chat model or LLM that reports LangChain's standard ``ls_model_name`` /
``ls_provider`` metadata (ChatOpenAI, ChatAnthropic, ChatGoogleGenerativeAI, ChatVertexAI,
AzureChatOpenAI, ...), sync and async. A ``ChatOpenAI`` pointed at OpenRouter
(``base_url="https://openrouter.ai/api/v1"``) is detected and gets OpenRouter's schedule.

Requires ``pip install "endofmodel[langchain]"``.
"""

from __future__ import annotations

import threading
from typing import Any
from uuid import UUID

try:
    from langchain_core.callbacks import BaseCallbackHandler
except ImportError as exc:  # pragma: no cover
    raise ImportError(
        "endofmodel.integrations.langchain needs langchain-core: "
        'pip install "endofmodel[langchain]"'
    ) from exc

from . import provider_from_url, provider_name, report_request, report_response

__all__ = ["EndOfModelCallbackHandler"]

_BASE_URL_KEYS = ("base_url", "openai_api_base", "api_base", "anthropic_api_url", "endpoint")


class EndOfModelCallbackHandler(BaseCallbackHandler):
    """LangChain callback handler. Each model is reported once per process.

    ``provider`` forces where the model is served from (e.g. ``"openrouter"``) when it
    can't be detected from the model's settings.
    """

    run_inline = True  # cheap and thread-safe: no need for LangChain's thread pool
    raise_error = False

    def __init__(self, provider: str | None = None) -> None:
        super().__init__()
        self.provider = provider_name(provider)
        self._runs: dict[UUID, tuple] = {}
        self._lock = threading.Lock()

    # ----------------------------------------------------------------- start
    def on_chat_model_start(self, serialized: Any, messages: Any, *, run_id: UUID, **kw) -> None:
        self._start(serialized, run_id, kw)

    def on_llm_start(self, serialized: Any, prompts: Any, *, run_id: UUID, **kw) -> None:
        self._start(serialized, run_id, kw)

    def _start(self, serialized: Any, run_id: UUID, kw: dict) -> None:
        model, provider = self._model_and_provider(serialized, kw)
        if not model:
            return
        report_request(model, provider)
        streaming = bool((kw.get("invocation_params") or {}).get("stream"))
        with self._lock:
            self._runs[run_id] = (model, provider, streaming)

    def _model_and_provider(self, serialized: Any, kw: dict) -> tuple:
        meta = kw.get("metadata") or {}
        params = kw.get("invocation_params") or {}
        ser_kwargs = (serialized.get("kwargs") if isinstance(serialized, dict) else None) or {}
        model = (
            meta.get("ls_model_name")
            or params.get("model")
            or params.get("model_name")
            or params.get("model_id")
            or ser_kwargs.get("model")
            or ser_kwargs.get("model_name")
        )
        provider = self.provider
        if provider is None:
            for key in _BASE_URL_KEYS:
                provider = provider_from_url(ser_kwargs.get(key) or params.get(key))
                if provider:
                    break
        if provider is None:
            provider = provider_name(meta.get("ls_provider"))
        return (model if isinstance(model, str) else None), provider

    # ------------------------------------------------------------------- end
    def on_llm_end(self, response: Any, *, run_id: UUID, **kw) -> None:
        with self._lock:
            run = self._runs.pop(run_id, None)
        if not run:
            return
        model, provider, streaming = run
        if not streaming:
            report_response(model, _served_model(response), provider)

    def on_llm_error(self, error: BaseException, *, run_id: UUID, **kw) -> None:
        with self._lock:
            self._runs.pop(run_id, None)


def _served_model(response: Any) -> str | None:
    """The model that answered, from ``llm_output`` or the first message's metadata."""
    out = getattr(response, "llm_output", None) or {}
    served = out.get("model_name") or out.get("model")
    if not served:
        try:
            msg = response.generations[0][0].message
            meta = getattr(msg, "response_metadata", None) or {}
            served = meta.get("model_name") or meta.get("model")
        except (AttributeError, IndexError, TypeError):
            served = None
    return served if isinstance(served, str) else None
