"""LiteLLM integration: warn about deprecated, retired and silently redirected models.

::

    import litellm
    from endofmodel.integrations.litellm import install

    install()   # or: litellm.callbacks = [EndOfModelLiteLLM()]
    litellm.completion(model="openrouter/openai/gpt-5", messages=[...])
    # DeprecatedModelWarning: endofmodel: openai/gpt-5 (via OpenRouter) is deprecated ...

LiteLLM proxy (``config.yaml``)::

    litellm_settings:
      callbacks: endofmodel.integrations.litellm.handler

Works for ``completion``/``acompletion``, streaming, embeddings and the Router. LiteLLM
tells the callback which provider it routed to, so OpenRouter models get OpenRouter's
own retirement schedule.

Requires ``pip install "endofmodel[litellm]"``.
"""

from __future__ import annotations

from typing import Any

try:
    import litellm
    from litellm.integrations.custom_logger import CustomLogger
except ImportError as exc:  # pragma: no cover
    raise ImportError(
        'endofmodel.integrations.litellm needs LiteLLM: pip install "endofmodel[litellm]"'
    ) from exc

from . import provider_name, report_request, report_response

__all__ = ["EndOfModelLiteLLM", "handler", "install"]


def _provider(kwargs: dict) -> str | None:
    params = kwargs.get("litellm_params") or {}
    return provider_name(params.get("custom_llm_provider") or kwargs.get("custom_llm_provider"))


def _served(response_obj: Any) -> str | None:
    model = getattr(response_obj, "model", None)
    if model is None and isinstance(response_obj, dict):
        model = response_obj.get("model")
    return model if isinstance(model, str) else None


class EndOfModelLiteLLM(CustomLogger):
    """LiteLLM callback. Each model is reported once per process."""

    # Called before every request, for sync and async calls alike.
    def log_pre_api_call(self, model: str, messages: Any, kwargs: dict) -> None:
        report_request(model or kwargs.get("model"), _provider(kwargs))

    def log_success_event(self, kwargs: dict, response_obj: Any, start_time, end_time) -> None:
        self._check_response(kwargs, response_obj)

    async def async_log_success_event(
        self, kwargs: dict, response_obj: Any, start_time, end_time
    ) -> None:
        self._check_response(kwargs, response_obj)

    def _check_response(self, kwargs: dict, response_obj: Any) -> None:
        if kwargs.get("stream"):
            return  # the served model of an assembled stream isn't reliable
        report_response(kwargs.get("model"), _served(response_obj), _provider(kwargs))


# A ready-made instance, for the LiteLLM proxy config (``callbacks: <module>.handler``).
handler = EndOfModelLiteLLM()


def install() -> EndOfModelLiteLLM:
    """Add the endofmodel callback to ``litellm.callbacks`` (once) and return it."""
    callbacks = litellm.callbacks if isinstance(litellm.callbacks, list) else []
    for cb in callbacks:
        if isinstance(cb, EndOfModelLiteLLM):
            return cb
    callbacks.append(handler)
    litellm.callbacks = callbacks
    return handler
