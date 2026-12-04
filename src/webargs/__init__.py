from __future__ import annotations

# Make marshmallow's validation functions importable from webargs
from marshmallow import validate
from marshmallow.utils import missing

from webargs import fields
from webargs.core import (
    BindingConflict,
    BindingConflictReport,
    BindingRecord,
    CONFLICT_ERROR,
    CONFLICT_NAMESPACE,
    CONFLICT_OVERRIDE,
    Source,
    ValidationError,
    WebargsBindingError,
)

__all__ = (
    "BindingConflict",
    "BindingConflictReport",
    "BindingRecord",
    "CONFLICT_ERROR",
    "CONFLICT_NAMESPACE",
    "CONFLICT_OVERRIDE",
    "Source",
    "ValidationError",
    "WebargsBindingError",
    "fields",
    "missing",
    "validate",
)
