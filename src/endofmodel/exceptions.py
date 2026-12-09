"""Warnings and exceptions raised by endofmodel."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:  # pragma: no cover
    from .core import ModelStatus


class EndOfModelWarning(UserWarning):
    """Base class for every warning endofmodel emits."""


class DeprecatedModelWarning(EndOfModelWarning):
    """The model still works but has an announced retirement date."""


class RetiredModelWarning(EndOfModelWarning):
    """The model is past its retirement date: calls fail or get redirected."""


class ModelRedirectedWarning(EndOfModelWarning):
    """The provider answered with a different model than the one requested."""


class UnknownModelWarning(EndOfModelWarning):
    """The ID looks like a tracked provider's model but is on none of its lists."""


class ModelNotFoundWarning(EndOfModelWarning):
    """The provider answered "model not found" for a model endofmodel had no retirement
    record for."""


class ModelRetiredError(Exception):
    """Raised when a call fails because the model has been retired."""

    def __init__(self, status: ModelStatus, message: str | None = None):
        self.status = status
        super().__init__(message or status.describe())


class ModelExpiringError(Exception):
    """Raised by :func:`endofmodel.assert_models_ok` when a model is too close to retirement."""

    def __init__(self, problems: list[ModelStatus]):
        self.problems = problems
        lines = "\n".join(f"  - {p.describe()}" for p in problems)
        super().__init__(f"{len(problems)} model(s) retired or retiring soon:\n{lines}")


class ModelNotFoundError(Exception):
    """Raised by :func:`endofmodel.translate_errors` when the provider says a model doesn't
    exist and endofmodel has no retirement record for it (a typo, or a retirement missing
    from endofmodel's data)."""

    def __init__(self, model: str, status: ModelStatus, message: str):
        self.model = model
        self.status = status
        super().__init__(message)
