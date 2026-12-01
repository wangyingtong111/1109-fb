from __future__ import annotations

from typing import TYPE_CHECKING, Any, Callable

from attrs import NOTHING, Attribute, Factory

from .._compat import get_args, is_annotated, is_bare_final
from ..dispatch import StructureHook
from ..errors import StructureHandlerNotFoundError
from ..fns import raise_error
from ._consts import AttributeOverride, neutral

if TYPE_CHECKING:
    from ..converters import BaseConverter


#: Builds a structure hook from a piece of ``Annotated`` metadata.
#:
#: The returned hook has the usual ``(value, type) -> value`` shape of a cattrs
#: structure hook.
MetadataStructureHookFactory = Callable[
    [Any, "BaseConverter"], Callable[[Any, Any], Any]
]

#: Builds an unstructure hook from a piece of ``Annotated`` metadata.
#:
#: The returned hook has the usual ``(value) -> value`` shape of a cattrs
#: unstructure hook.
MetadataUnstructureHookFactory = Callable[
    [Any, "BaseConverter"], Callable[[Any], Any]
]


class AnnotatedMetadata:
    """Base class for user-defined ``typing.Annotated`` metadata.

    Subclass it (directly, or with ``attrs``/``dataclass``) to create a marker
    carrying the external measurement meaning of a field. The class itself has
    no behavior; rules are supplied per converter through
    :meth:`~cattrs.BaseConverter.register_annotated_metadata_hook`.
    """


def annotated_override(
    type: Any, converter: "BaseConverter", default: AttributeOverride = neutral
) -> AttributeOverride:
    """Resolve the per-field override for an annotated field.

    The converter translates any registered :class:`AnnotatedMetadata` it
    finds into an override supplying the field hooks. An explicit
    :class:`AttributeOverride` (the historical ``Annotated[T, override(...)]``
    form) then takes priority for each knob it actually sets, while leaving
    the metadata-derived hooks in place for everything it omits.

    Annotations without a recognized meaning resolve to ``default``, so fields
    without a declared measurement keep their original behavior.
    """
    if not is_annotated(type):
        return default

    explicit = None
    metadata = None
    for arg in get_args(type):
        if isinstance(arg, AttributeOverride):
            explicit = arg
        elif isinstance(arg, AnnotatedMetadata) and metadata is None:
            metadata = arg

    if metadata is not None:
        # Metadata contributes the un/structure hooks; an explicit override
        # keeps priority for every knob it actually sets (rename, omit, ...).
        metadata_override = converter._metadata_override(metadata, default)
    else:
        metadata_override = default

    if explicit is None:
        return metadata_override

    # Explicit per-field overrides win, but fall back to the metadata-derived
    # hooks for the directions the explicit override leaves untouched.
    return AttributeOverride(
        omit_if_default=(
            explicit.omit_if_default
            if explicit.omit_if_default is not None
            else metadata_override.omit_if_default
        ),
        rename=(
            explicit.rename
            if explicit.rename is not None
            else metadata_override.rename
        ),
        omit=explicit.omit if explicit.omit is not None else metadata_override.omit,
        struct_hook=(
            explicit.struct_hook
            if explicit.struct_hook is not None
            else metadata_override.struct_hook
        ),
        unstruct_hook=(
            explicit.unstruct_hook
            if explicit.unstruct_hook is not None
            else metadata_override.unstruct_hook
        ),
    )


def find_structure_handler(
    a: Attribute, type: Any, c: BaseConverter, prefer_attrs_converters: bool = False
) -> StructureHook | None:
    """Find the appropriate structure handler to use.

    Return `None` if no handler should be used.
    """
    try:
        if a.converter is not None and prefer_attrs_converters:
            # If the user as requested to use attrib converters, use nothing
            # so it falls back to that.
            handler = None
        elif (
            a.converter is not None and not prefer_attrs_converters and type is not None
        ):
            try:
                handler = c.get_structure_hook(type, cache_result=False)
            except StructureHandlerNotFoundError:
                handler = None
            else:
                # The legacy way, should still work.
                if handler == raise_error:
                    handler = None
        elif type is not None:
            if (
                is_bare_final(type)
                and a.default is not NOTHING
                and not isinstance(a.default, Factory)
            ):
                # This is a special case where we can use the
                # type of the default to dispatch on.
                type = a.default.__class__
                handler = c.get_structure_hook(type, cache_result=False)
                if handler == c._structure_call:
                    # Finals can't really be used with _structure_call, so
                    # we wrap it so the rest of the toolchain doesn't get
                    # confused.

                    def handler(v, _, _h=handler):
                        return _h(v, type)

            else:
                handler = c.get_structure_hook(type, cache_result=False)
        else:
            handler = c.structure
        return handler
    except RecursionError:
        # This means we're dealing with a reference cycle, so use late binding.
        return c.structure
