"""High level strategies for converters."""

from ._class_methods import use_class_methods
from ._explainable import (
    PROBEABLE_HOOK_ATTR,
    configure_probing_union,
    is_probeable_hook,
    mark_probeable,
)
from ._subclasses import include_subclasses
from ._unions import configure_tagged_union, configure_union_passthrough

__all__ = [
    "PROBEABLE_HOOK_ATTR",
    "configure_probing_union",
    "configure_tagged_union",
    "configure_union_passthrough",
    "include_subclasses",
    "is_probeable_hook",
    "mark_probeable",
    "use_class_methods",
]
