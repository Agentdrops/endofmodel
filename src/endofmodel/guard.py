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

import asyncio
import json
import logging
import re
import threading
import warnings
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any
from urllib.parse import unquote

from .core import ModelStatus, Status, check
from .exceptions import (
    DeprecatedModelWarning,
    ModelNotFoundError,
    ModelNotFoundWarning,
    ModelRedirectedWarning,
    ModelRetiredError,
    RetiredModelWarning,
    UnknownModelWarning,
)
from .platforms import AZURE, BEDROCK, PLATFORMS, VERTEX
from .registry import first_load_may_block, normalize

logger = logging.getLogger("endofmodel")

_HOST_PROVIDER = {
    "api.openai.com": "openai",
    "api.anthropic.com": "anthropic",
    "claude.googleapis.com": "anthropic",  # Claude on Google Cloud (Anthropic managed)
    "generativelanguage.googleapis.com": "gemini",
    "openrouter.ai": "openrouter",
    "api.mistral.ai": "mistral",
    "api.groq.com": "groq",
    "api.fireworks.ai": "fireworks",
    "api.cohere.com": "cohere",
    "api.cohere.ai": "cohere",
    "api.x.ai": "xai",
    "api.deepseek.com": "deepseek",
    "api.together.xyz": "together",
    "api.together.ai": "together",
    "api.perplexity.ai": "perplexity",
    "dashscope.aliyuncs.com": "qwen",
    "dashscope-intl.aliyuncs.com": "qwen",
    "api.ai21.com": "ai21",
}
# Microsoft Foundry / Azure OpenAI resources: the body's "model" is a deployment name.
_AZURE_HOST = re.compile(
    r"[a-z0-9-]+\.(?:openai\.azure\.com|services\.ai\.azure\.com|cognitiveservices\.azure\.com)"
)
_AZURE_DEPLOYMENT = re.compile(r"/openai/deployments/(?P<name>[^/]+)/")
_GEMINI_PATH = re.compile(r"/models/([^/:]+):(\w+)")
# Amazon Bedrock runtime: the model ID (URL-encoded, may be an ARN) is in the path.
# Hosts per AWS's endpoint rules: commercial and GovCloud (*.amazonaws.com), dual-stack
# (*.api.aws), China (*.amazonaws.com.cn, *.api.amazonwebservices.com.cn), FIPS variants.
_BEDROCK_HOST = re.compile(
    r"bedrock-(?:runtime|mantle)(?:-fips)?\.[a-z0-9-]+\."
    r"(?:amazonaws\.com(?:\.cn)?|api\.aws|api\.amazonwebservices\.com\.cn)"
)
_BEDROCK_PATH = re.compile(
    r"/model/(?P<model>[^/]+)/(?P<op>invoke|invoke-with-response-stream|converse|converse-stream)"
)
# Vertex AI: .../publishers/anthropic/models/claude-3-opus@20240229:rawPredict
_VERTEX_PATH = re.compile(r"/publishers/(?P<publisher>[^/]+)/models/(?P<model>[^/:]+):(?P<op>\w+)")
REPORT_URL = "https://github.com/Agentdrops/endofmodel/issues/new?template=deprecation.yml"
# How providers word "this model doesn't exist" (Anthropic: not_found_error, OpenAI:
# model_not_found / "does not exist", Gemini: "is not found", Mistral: invalid_model).
_NOT_FOUND = re.compile(
    r"not[_ ]found|does not exist|no such model|unknown model|invalid[_ ]model", re.IGNORECASE
)
_NOT_FOUND_CODES = (400, 404, 410)


# --------------------------------------------------------------------------- events


@dataclass(frozen=True)
class Event:
    kind: str  # "deprecated" | "retired" | "redirected" | "unknown" | "not_found"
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
        if self.kind == "not_found":
            return f"endofmodel: {_not_found_message(self.model)}"
        return f"endofmodel: {self.status.describe()}"


def _not_found_message(model: str) -> str:
    return (
        f"the provider says model {model!r} does not exist, and endofmodel has no retirement "
        f"record for it. Check it for a typo. If the model was retired, please report it so "
        f"everyone gets warned: {REPORT_URL}"
    )


def is_model_not_found(text: str) -> bool:
    """True if an error body / message reads like the provider's "model not found"."""
    return "model" in text.lower() and bool(_NOT_FOUND.search(text))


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
    "unknown": UnknownModelWarning,
    "not_found": ModelNotFoundWarning,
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
    elif status.status is Status.UNKNOWN:
        _emit(Event("unknown", model, status), once)
    return status


def report_not_found(
    model: str, provider: str | None = None, *, once: bool = True
) -> ModelStatus | None:
    """The provider answered "model not found" for ``model``. Emit a ``not_found`` event,
    unless endofmodel already knows the model is retired (that was reported on the request).
    Returns the status if an event was emitted."""
    status = check(model, provider)
    if status.status in (Status.RETIRED, Status.REDIRECTED):
        return None
    _emit(Event("not_found", model, status), once)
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


def _body_streams(request: Any) -> bool:
    try:
        body = json.loads(request.content or b"{}")
    except Exception:
        return False
    return bool(isinstance(body, dict) and body.get("stream"))


def model_from_request(request: Any) -> tuple:
    """Return ``(model, provider_hint, is_streaming)`` for an ``httpx.Request``."""
    host, path = request.url.host, request.url.path
    provider = _HOST_PROVIDER.get(host)
    if _AZURE_HOST.fullmatch(host):
        provider = AZURE
        m = _AZURE_DEPLOYMENT.search(path)
        if m:
            return unquote(m["name"]), AZURE, _body_streams(request)
    if _BEDROCK_HOST.fullmatch(host):
        provider = BEDROCK
        m = _BEDROCK_PATH.search(request.url.raw_path.decode("ascii", "replace"))
        if m:
            return unquote(m["model"]), BEDROCK, m["op"].endswith("stream")
    m = _VERTEX_PATH.search(path)
    if m:
        model = f"publishers/{m['publisher']}/models/{m['model']}"
        return model, VERTEX, m["op"].lower().startswith("stream")
    m = _GEMINI_PATH.search(path)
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
    if not model:
        return
    if response.status_code < 400:
        # Bedrock and Vertex answer with the author's own ID ("claude-3-haiku-20240307" for
        # "us.anthropic.claude-3-haiku-20240307-v1:0"): not a redirect.
        if provider not in PLATFORMS:
            check_served_model(model, _served_model(response), provider)
    elif response.status_code in _NOT_FOUND_CODES and is_model_not_found(response.text):
        report_not_found(model, provider)


def _should_read(response: Any) -> bool:
    model, _, streaming = model_from_request(response.request)
    code = response.status_code
    return bool(model) and not streaming and (code < 400 or code in _NOT_FOUND_CODES)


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
    # With auto-update on, the first check may download data (blocking urllib, a few seconds
    # at most): do that one in a thread so it never stalls the event loop.
    if first_load_may_block():
        try:
            asyncio.get_running_loop()
        except RuntimeError:  # not asyncio (e.g. trio): check inline
            pass
        else:
            await asyncio.to_thread(_on_request, request)
            return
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


def _http_module(kwargs: dict, library: str | None = None):
    """Pick the library for a new client: the one asked for, else the one the given transport
    belongs to, else the preferred one."""
    modules = _http_modules()
    if library is not None:
        for mod in modules:
            if mod.__name__ == library:
                return mod
        raise ImportError(f"{library} is not installed: pip install {library}")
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


def http_client(library: str | None = None, **kwargs: Any):
    """An HTTP client with endofmodel hooks, for ``OpenAI(http_client=...)`` and friends.

    Returns an ``httpx2.Client`` when ``httpx2`` is installed (current OpenAI and Anthropic
    SDKs), otherwise an ``httpx.Client``. SDKs that need plain httpx (Groq, Cohere, Mistral)
    take ``library="httpx"``. Extra kwargs go to the client.
    """
    mod = _http_module(kwargs, library)
    kwargs["event_hooks"] = _merge_hooks(kwargs.get("event_hooks"), _on_request, _on_response)
    return mod.Client(**kwargs)


def async_http_client(library: str | None = None, **kwargs: Any):
    """Async version of :func:`http_client` (for ``AsyncOpenAI``, ``AsyncAnthropic``...)."""
    mod = _http_module(kwargs, library)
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


def _failed_model(exc: BaseException, model: str | None) -> tuple:
    """``(model, provider)`` for a provider error that can mean "no such model", else
    ``(None, None)``."""
    response = getattr(exc, "response", None)
    code = getattr(exc, "status_code", None) or getattr(response, "status_code", None)
    if code not in _NOT_FOUND_CODES:
        code = getattr(exc, "code", None)
    if code not in _NOT_FOUND_CODES:
        return None, None
    provider = None
    if model is None:
        request = getattr(response, "request", None)
        if request is not None:
            model, provider, _ = model_from_request(request)
    return model, provider


def _error_text(exc: BaseException) -> str:
    text = str(exc)
    try:
        text += " " + exc.response.text  # type: ignore[attr-defined]
    except Exception:
        pass
    return text


@contextmanager
def translate_errors(model: str | None = None) -> Iterator[None]:
    """Turn an opaque 400/404 from a retired model into :class:`ModelRetiredError`, and a
    "model not found" for a model endofmodel has no record of into
    :class:`ModelNotFoundError` (with a link to report it).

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
    except ModelNotFoundError:
        raise
    except Exception as exc:
        failed, provider = _failed_model(exc, model)
        if not failed:
            raise
        status = check(failed, provider)
        if status.status is Status.RETIRED:
            raise ModelRetiredError(status) from exc
        if status.status is not Status.REDIRECTED and is_model_not_found(_error_text(exc)):
            raise ModelNotFoundError(failed, status, _not_found_message(failed)) from exc
        raise
