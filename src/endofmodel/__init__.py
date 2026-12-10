"""endofmodel: know before your LLM model dies.

Quick start::

    import endofmodel

    endofmodel.check("gpt-4o-2024-05-13").describe()
    # 'gpt-4o-2024-05-13 (openai) was retired on 2026-10-23 ... -> use gpt-5.6-sol'

    from openai import OpenAI
    client = OpenAI(http_client=endofmodel.http_client())   # warns on every deprecated call
"""

from __future__ import annotations

__version__ = "0.5.0"

from .core import ModelStatus, Status, assert_models_ok, check
from .exceptions import (
    DeprecatedModelWarning,
    EndOfModelWarning,
    ModelExpiringError,
    ModelNotFoundError,
    ModelNotFoundWarning,
    ModelRedirectedWarning,
    ModelRetiredError,
    RetiredModelWarning,
    UnknownModelWarning,
)
from .guard import (
    Event,
    async_http_client,
    check_served_model,
    http_client,
    on_event,
    translate_errors,
    warn_if_deprecated,
    wrap,
)
from .registry import data_info, get_registry, reload
from .remote import refresh
from .scan import scan

__all__ = [
    "__version__",
    "check",
    "assert_models_ok",
    "ModelStatus",
    "Status",
    "http_client",
    "async_http_client",
    "wrap",
    "translate_errors",
    "warn_if_deprecated",
    "check_served_model",
    "on_event",
    "Event",
    "scan",
    "get_registry",
    "reload",
    "refresh",
    "data_info",
    "EndOfModelWarning",
    "DeprecatedModelWarning",
    "RetiredModelWarning",
    "ModelRedirectedWarning",
    "ModelRetiredError",
    "ModelExpiringError",
    "UnknownModelWarning",
    "ModelNotFoundWarning",
    "ModelNotFoundError",
]
