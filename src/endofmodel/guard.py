"""Runtime guard: watch real API traffic and warn about deprecated / retired /
silently-redirected models.

It hooks in at the HTTP layer (``httpx`` / ``httpx2`` event hooks) instead of
monkeypatching SDK methods, so it keeps working across SDK releases. The OpenAI and
Anthropic Python SDKs both accept a custom ``http_client``::

    from openai import OpenAI
    import endofmodel

    client = OpenAI(http_client=endofmodel.http_client())

Hooks never raise: SDKs wrap exceptions from the transport into generic
connection errors and retry them, which would hide the real cause. Hooks only
emit warnings / log records / events. To turn a provider's "model not found"
error into a clear :class:`ModelRetiredError`, use :func:`translate_errors`.
"""

from __future__ import annotations

import json
import logging
import re
import threading
import warnings
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any

from .core import ModelStatus, Status, check
from .exceptions import (
    DeprecatedModelWarning,
    ModelRedirectedWarning,
    ModelRetiredError,
    RetiredModelWarning,
)
from .registry import normalize

logger = logging.getLogger("endofmodel")

_HOST_PROVIDER = {
    "api.openai.com": "openai",
    "api.anthropic.com": "anthropic",
    "generativelanguage.googleapis.com": "gemini",
    "openrouter.ai": "openrouter",
}
_GEMINI_PATH = re.compile(r"/models/([^/:]+):(\w+)")


# --------------------------------------------------------------------------- events


@dataclass(frozen=True)
class Event:
    kind: str  # "deprecated" | "retired" | "redirected"
    model: str  # model the code asked for
    status: ModelStatus
    served_model: str | None = None  # model that actually answered (redirects only)

    @property
    def message(self) -> str:
        if self.kind == "redirected" and self.served_model:
            return (
                f"endofmodel: requested {self.model!r} but the provider answered with "
                f"{self.served_model!r}. The model may have been retired and silently "
                f"redirected; outputs can differ."
            )
        return f"endofmodel: {self.status.describe()}"


_listeners: list = []
_seen: set = set()
_lock = threading.Lock()


def on_event(fn: Callable[[Event], Any]) -> Callable[[Event], Any]:
    """Register a callback (usable as a decorator) for every new event.

    Use it to forward alerts to Slack, email, Sentry, OpenTelemetry, metrics...
    """
    _listeners.append(fn)
    return fn


def clear_listeners() -> None:
    _listeners.clear()


def reset_seen() -> None:
    """Forget which models were already reported (they are reported once per process)."""
    with _lock:
        _seen.clear()


_WARNING_CLASS = {
    "deprecated": DeprecatedModelWarning,
    "retired": RetiredModelWarning,
    "redirected": ModelRedirectedWarning,
}


def _emit(event: Event, once: bool) -> None:
    key = (event.kind, event.model.lower(), (event.served_model or "").lower())
    with _lock:
        if once and key in _seen:
            return
        _seen.add(key)
    logger.warning(event.message)
    warnings.warn(event.message, _WARNING_CLASS[event.kind], stacklevel=3)
    for fn in list(_listeners):
        try:
            fn(event)
        except Exception:  # a broken notifier must never break the app
            logger.exception("endofmodel: event listener %r failed", fn)


def warn_if_deprecated(
    model: str, provider: str | None = None, *, once: bool = True
) -> ModelStatus:
    """Check ``model`` and emit a warning/event if it is deprecated, retired or redirected."""
    status = check(model, provider)
    if status.status is Status.DEPRECATED:
        _emit(Event("deprecated", model, status), once)
    elif status.status in (Status.RETIRED, Status.REDIRECTED):
        _emit(Event("retired", model, status), once)
    return status


def check_served_model(
    requested: str, served: str | None, provider: str | None = None, *, once: bool = True
) -> bool:
    """Return True (and emit an event) if ``served`` is a different model than ``requested``.

    Dated snapshots are not redirects: asking for ``gpt-4o`` and getting
    ``gpt-4o-2024-08-06`` is normal. Moving aliases (``*-latest``) are skipped.
    """
    if not served:
        return False
    # Compare the last path segment, so routing prefixes don't count as a redirect:
    # "openrouter/openai/gpt-5" requested, "openai/gpt-5" served.
    req = normalize(requested)[0].rsplit("/", 1)[-1]
    got = normalize(served)[0].rsplit("/", 1)[-1]
    if got == req or got.startswith(req) or req.startswith(got) or "latest" in req:
        return False
    _emit(Event("redirected", requested, check(requested, provider), served_model=served), once)
    return True


# --------------------------------------------------------------------------- request parsing


def model_from_request(request: Any) -> tuple:
    """Return ``(model, provider_hint, is_streaming)`` for an ``httpx.Request``."""
    provider = _HOST_PROVIDER.get(request.url.host)
    m = _GEMINI_PATH.search(request.url.path)
    if m:
        return m.group(1), "gemini", m.group(2).lower().startswith("stream")
    try:
        raw = request.content
    except Exception:  # streaming upload body: not inspectable
        return None, provider, False
    if not raw or not raw.lstrip().startswith(b"{"):
        return None, provider, False
    try:
        body = json.loads(raw)
    except ValueError:
        return None, provider, False
    model = body.get("model") if isinstance(body, dict) else None
    return (model if isinstance(model, str) else None), provider, bool(body.get("stream"))


def _served_model(response: Any) -> str | None:
    if "json" not in response.headers.get("content-type", ""):
        return None
    try:
        body = response.json()
    except ValueError:
        return None
    if isinstance(body, dict):
        return body.get("model") or body.get("modelVersion")
    return None


# --------------------------------------------------------------------------- httpx hooks


def _on_request(request: Any) -> None:
    try:
        model, provider, _ = model_from_request(request)
        if model:
            warn_if_deprecated(model, provider)
    except Warning:
        raise  # user turned warnings into errors on purpose
    except Exception:
        logger.debug("endofmodel: request hook failed", exc_info=True)


def _after_response(response: Any) -> None:
    model, provider, _ = model_from_request(response.request)
    if model and response.status_code < 400:
        check_served_model(model, _served_model(response), provider)


def _should_read(response: Any) -> bool:
    model, _, streaming = model_from_request(response.request)
    return bool(model) and not streaming and response.status_code < 400


def _on_response(response: Any) -> None:
    try:
        if _should_read(response):
            response.read()
            _after_response(response)
    except Warning:
        raise
    except Exception:
        logger.debug("endofmodel: response hook failed", exc_info=True)


async def _on_request_async(request: Any) -> None:
    _on_request(request)


async def _on_response_async(response: Any) -> None:
    try:
        if _should_read(response):
            await response.aread()
            _after_response(response)
    except Warning:
        raise
    except Exception:
        logger.debug("endofmodel: response hook failed", exc_info=True)


def _http_modules() -> list:
    """The installed HTTP libraries, preferred first.

    Current OpenAI (3.x) and Anthropic (2.x) SDKs use ``httpx2`` and Anthropic rejects
    plain ``httpx`` clients, so ``httpx2`` wins when it is installed. Older SDKs use ``httpx``.
    """
    modules = []
    for name in ("httpx2", "httpx"):
        try:
            modules.append(__import__(name))
        except ImportError:
            pass
    if not modules:  # pragma: no cover
        raise ImportError("The runtime guard needs httpx: pip install 'endofmodel[guard]'")
    return modules


def _http_module(kwargs: dict):
    """Pick the library for a new client: the one the given transport belongs to, if any."""
    modules = _http_modules()
    transport = kwargs.get("transport")
    if transport is not None:
        root = type(transport).__module__.split(".")[0]
        for mod in modules:
            if mod.__name__ == root:
                return mod
    return modules[0]


def _merge_hooks(existing: dict | None, req: Callable, resp: Callable) -> dict:
    hooks = {k: list(v) for k, v in (existing or {}).items()}
    hooks.setdefault("request", []).append(req)
    hooks.setdefault("response", []).append(resp)
    return hooks


def http_client(**kwargs: Any):
    """An HTTP client with endofmodel hooks, for ``OpenAI(http_client=...)`` and friends.

    Returns an ``httpx2.Client`` when ``httpx2`` is installed (current OpenAI and Anthropic
    SDKs), otherwise an ``httpx.Client``. Extra kwargs go to the client.
    """
    mod = _http_module(kwargs)
    kwargs["event_hooks"] = _merge_hooks(kwargs.get("event_hooks"), _on_request, _on_response)
    return mod.Client(**kwargs)


def async_http_client(**kwargs: Any):
    """Async version of :func:`http_client` (for ``AsyncOpenAI``, ``AsyncAnthropic``...)."""
    mod = _http_module(kwargs)
    kwargs["event_hooks"] = _merge_hooks(
        kwargs.get("event_hooks"), _on_request_async, _on_response_async
    )
    return mod.AsyncClient(**kwargs)


def wrap(client: Any) -> Any:
    """Attach the guard to an existing OpenAI / Anthropic SDK client in place.

    Works with SDKs that keep their ``httpx`` / ``httpx2`` client on ``client._client``
    (OpenAI, Anthropic and other Stainless-generated SDKs). Prefer passing
    ``http_client=endofmodel.http_client()`` when you create the client.
    """
    http = getattr(client, "_client", None)
    for mod in _http_modules():
        if isinstance(http, mod.AsyncClient):
            http.event_hooks = _merge_hooks(http.event_hooks, _on_request_async, _on_response_async)
            return client
        if isinstance(http, mod.Client):
            http.event_hooks = _merge_hooks(http.event_hooks, _on_request, _on_response)
            return client
    raise TypeError(
        f"Don't know how to wrap {type(client).__name__}; "
        "pass http_client=endofmodel.http_client() instead."
    )


# --------------------------------------------------------------------------- error translation


def _retired_status_from_exc(exc: BaseException, model: str | None) -> ModelStatus | None:
    code = getattr(exc, "status_code", None) or getattr(exc, "code", None)
    if code not in (400, 404, 410):
        return None
    provider = None
    if model is None:
        request = getattr(getattr(exc, "response", None), "request", None)
        if request is not None:
            model, provider, _ = model_from_request(request)
    if not model:
        return None
    status = check(model, provider)
    return status if status.status is Status.RETIRED else None


@contextmanager
def translate_errors(model: str | None = None) -> Iterator[None]:
    """Turn an opaque 400/404 from a retired model into :class:`ModelRetiredError`.

    ::

        with endofmodel.translate_errors():
            client.chat.completions.create(model="gpt-4-0613", messages=[...])
        # ModelRetiredError: gpt-4-0613 (openai) was retired on 2026-10-23 ... -> use gpt-5.6-sol

    ``model`` is optional: it is read from the failed request when the SDK
    exposes it (OpenAI, Anthropic). Pass it explicitly for other SDKs.
    """
    try:
        yield
    except ModelRetiredError:
        raise
    except Exception as exc:
        status = _retired_status_from_exc(exc, model)
        if status is not None:
            raise ModelRetiredError(status) from exc
        raise
