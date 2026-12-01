"""Support for custom ``typing.Annotated`` metadata.

cattrs recognizes :class:`~cattrs.gen.AttributeOverride` instances stored in
``typing.Annotated`` metadata out of the box (see :func:`cattrs.gen.override`).

This module makes the same mechanism available to *user-defined* metadata: a
piece of metadata can describe how the annotated field is read from, or written
to, an external representation. The actual rules are owned by the
:class:`~cattrs.Converter` that generates the hooks, so two converters may
attach different version rules to the very same annotation.

Metadata only takes effect when a converter has a rule registered for it;
annotations that no converter understands keep their default behavior.
"""

from __future__ import annotations

from .gen._shared import (
    AnnotatedMetadata,
    MetadataStructureHookFactory,
    MetadataUnstructureHookFactory,
    annotated_override,
)

__all__ = [
    "AnnotatedMetadata",
    "MetadataStructureHookFactory",
    "MetadataUnstructureHookFactory",
    "annotated_override",
]
