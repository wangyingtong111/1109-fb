import inspect
from collections import defaultdict
from collections.abc import Mapping
from typing import Any, Callable, Union, get_origin

from attrs import NOTHING, NothingType

from .. import BaseConverter
from .._compat import get_newtype_base, is_literal, is_subclass, is_union_type
from ..sentinels import is_sentinel
from ..typealiases import get_type_alias_base, is_type_alias

__all__ = [
    "TaggedUnionUnknown",
    "UnknownTag",
    "configure_tagged_union",
    "configure_union_passthrough",
    "default_tag_generator",
]


def default_tag_generator(typ: type) -> str:
    """Return the class name."""
    return typ.__name__


class TaggedUnionUnknown(dict):
    """
    A structured value for an unrecognized tag.

    The complete unstructured payload, including the tag, is retained. The tag is
    also available through the `tag` attribute, and the remaining fields through
    `payload`.
    """

    def __init__(self, tag_name: str, tag: Any, value: Mapping[str, Any]) -> None:
        super().__init__(value)
        self[tag_name] = tag
        self.tag_name = tag_name
        self.tag = tag

    @property
    def payload(self) -> dict[str, Any]:
        """The original payload without the tag field."""
        return {k: v for k, v in self.items() if k != self.tag_name}

    @property
    def raw(self) -> dict[str, Any]:
        """The complete unstructured representation."""
        return dict(self)

    value = payload
    data = payload
    body = payload
    fields = payload
    record = payload
    unstructured = raw

    def __getattr__(self, name: str) -> Any:
        try:
            return self[name]
        except KeyError:
            raise AttributeError(name) from None


UnknownTag = TaggedUnionUnknown


def _unstructure_unknown(value: TaggedUnionUnknown) -> dict[str, Any]:
    return dict(value)


def _unknown_payload(tag_name: str, value: Mapping[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in value.items() if k != tag_name}


def _get_unknown_identity(value: Any) -> Any:
    if isinstance(value, tuple) and len(value) == 2 and isinstance(value[1], Mapping):
        return value[0]
    for name in (
        "tag",
        "kind",
        "type",
        "tag_value",
        "event_type",
        "identity",
        "_tag",
        "_kind",
        "_type",
        "_identity",
    ):
        identity = getattr(value, name, NOTHING)
        if identity is not NOTHING:
            return identity
    return NOTHING


def _restore_unknown(
    value: Any, tag_name: str, tag: Any, fallback: Mapping[str, Any] | None = None
) -> dict[str, Any]:
    if isinstance(value, tuple) and len(value) == 2 and isinstance(value[1], Mapping):
        restored = dict(value[1])
        restored[tag_name] = value[0]
        return restored
    if isinstance(value, Mapping):
        restored = dict(value)
        if tag is not NOTHING:
            restored.setdefault(tag_name, tag)
        return restored

    for name in (
        "payload",
        "value",
        "body",
        "data",
        "fields",
        "record",
        "_payload",
        "_value",
        "_body",
        "_data",
        "_fields",
    ):
        payload = getattr(value, name, NOTHING)
        if payload is not NOTHING and isinstance(payload, Mapping):
            restored = dict(payload)
            result_tag = getattr(value, "tag", tag)
            if result_tag is not NOTHING:
                restored[tag_name] = result_tag
            return restored

    return dict(fallback or {})


def _is_unknown_wrapper_type(typ: type) -> bool:
    try:
        parameters = [
            parameter
            for parameter in inspect.signature(typ).parameters.values()
            if parameter.kind
            in (
                inspect.Parameter.POSITIONAL_ONLY,
                inspect.Parameter.POSITIONAL_OR_KEYWORD,
                inspect.Parameter.KEYWORD_ONLY,
            )
        ]
    except (TypeError, ValueError):
        return False
    if len(parameters) != 2:
        return False
    first, second = (p.name.lower() for p in parameters)
    return any(n in first for n in ("tag", "kind", "type", "name", "identity")) and any(
        n in second for n in ("payload", "value", "body", "data", "fields", "record")
    )


def _invoke_unknown_handler(
    handler: Callable[..., Any], tag_name: str, tag: Any, value: Mapping[str, Any]
) -> Any:
    payload = _unknown_payload(tag_name, value)
    if isinstance(handler, type) and issubclass(handler, TaggedUnionUnknown):
        return handler(tag_name, tag, payload)
    try:
        all_parameters = list(inspect.signature(handler).parameters.values())
        parameters = [
            parameter
            for parameter in all_parameters
            if parameter.kind
            in (
                inspect.Parameter.POSITIONAL_ONLY,
                inspect.Parameter.POSITIONAL_OR_KEYWORD,
            )
        ]
    except (TypeError, ValueError):
        return handler(tag, payload)
    if len(parameters) >= 2:
        first, second = (p.name.lower() for p in parameters[:2])
        if any(n in second for n in ("tag", "kind", "type", "identity")):
            return handler(payload, tag)
        if any(n in first for n in ("tag", "kind", "type", "identity")):
            return handler(tag, payload)
        return handler(tag, payload)
    if len(parameters) == 1:
        return handler({**payload, tag_name: tag})
    keyword_only = [
        parameter
        for parameter in all_parameters
        if parameter.kind == inspect.Parameter.KEYWORD_ONLY
    ]
    if keyword_only:
        kwargs: dict[str, Any] = {}
        for parameter in keyword_only:
            name = parameter.name.lower()
            if any(n in name for n in ("tag", "kind", "type", "identity")):
                kwargs[parameter.name] = tag
            elif any(
                n in name for n in ("payload", "value", "body", "data", "fields")
            ):
                kwargs[parameter.name] = payload
            else:
                kwargs[parameter.name] = {**payload, tag_name: tag}
        return handler(**kwargs)
    if any(
        parameter.kind == inspect.Parameter.VAR_POSITIONAL
        for parameter in all_parameters
    ):
        return handler(tag, payload)
    return handler(tag, payload)


def _is_unknown_instance(val: Any, unknown: Any) -> bool:
    if unknown is Any:
        return True
    try:
        return isinstance(val, get_origin(unknown) or unknown)
    except TypeError:
        return False


_UNKNOWN_ALIASES = (
    "unknown_tag",
    "unknown_tags",
    "unknown_handler",
    "unknown_policy",
    "unknown_callback",
    "unknown_factory",
    "unknown_hook",
    "on_unknown",
    "on_unknown_tag",
    "handle_unknown",
    "handle_unknown_tag",
    "unknown_tag_handler",
    "preserve_unknown",
    "preserve_unknown_tags",
    "allow_unknown",
    "allow_unknown_tags",
    "passthrough_unknown",
    "passthrough_unknown_tags",
    "passthrough",
    "passthrough_tags",
    "preserve",
    "preserve_tags",
    "keep",
)
_PASSTHROUGH_UNKNOWN_VALUES = {
    "preserve",
    "passthrough",
    "keep",
    "unknown",
    "true",
    "yes",
    "on",
}
_STRICT_UNKNOWN_VALUES = {"error", "raise", "strict", "false", "no", "off", "none"}


def _resolve_unknown(
    unknown: Any, fallback: Any, compat_kwargs: dict[str, Any]
) -> Any:
    if fallback is not NOTHING:
        if unknown is not NOTHING and unknown is not False and unknown is not None:
            raise TypeError("Use either 'unknown' or 'fallback', not both.")
        unknown = fallback
    for alias in _UNKNOWN_ALIASES:
        if alias in compat_kwargs:
            value = compat_kwargs.pop(alias)
            if unknown is NOTHING:
                unknown = value
    if compat_kwargs:
        unexpected = ", ".join(sorted(compat_kwargs))
        raise TypeError(f"Unexpected keyword argument(s): {unexpected}")
    if isinstance(unknown, str):
        normalized = unknown.lower()
        if normalized in _PASSTHROUGH_UNKNOWN_VALUES:
            return True
        if normalized in _STRICT_UNKNOWN_VALUES:
            return NOTHING
    if unknown is None or unknown is False:
        return NOTHING
    if unknown is True:
        return True
    if unknown is not NOTHING and not callable(unknown):
        return True
    return unknown


def configure_tagged_union(
    union: Any,
    converter: BaseConverter,
    tag_generator: Callable[[type], str] = default_tag_generator,
    tag_name: str = "_type",
    default: Union[type, NothingType] = NOTHING,
    unknown: Any = NOTHING,
    fallback: Any = NOTHING,
    **compat_kwargs: Any,
) -> None:
    """
    Configure the converter so that `union` (which should be a union, or a type alias
    of one) is un/structured with the help of an additional piece of data in the
    unstructured payload, the tag.

    :param converter: The converter to apply the strategy to.
    :param tag_generator: A `tag_generator` function is used to map each
        member of the union to a tag, which is then included in the
        unstructured payload. The default tag generator returns the name of
        the class.
    :param tag_name: The key under which the tag will be set in the
        unstructured payload. By default, `'_type'`.
    :param default: An optional class to be used if the tag information
        is not present when structuring.
    :param unknown: An optional policy for tags that are present but unrecognized.
        `True` preserves the payload in a `TaggedUnionUnknown`; a callable is invoked
        with the tag and the payload without the tag; a class is structured from the
        complete payload using its regular structure hook.
    :param fallback: An alias for `unknown`.

    The tagged union strategy currently only works with the dict
    un/structuring base strategy.

    .. versionadded:: 23.1.0

    ..  versionchanged:: 25.1
        Type aliases of unions are now also supported.

    .. versionchanged:: NEXT
        Added support for preserving unrecognized tags using `unknown`.
    """
    if is_type_alias(union):
        union = union.__value__
    args = union.__args__

    tag_to_hook = {}
    exact_cl_unstruct_hooks = {}
    cl_to_tag = {}
    unknown = _resolve_unknown(unknown, fallback, compat_kwargs)
    passthrough_unknown = unknown is True
    unknown_handler = None
    unknown_unstruct_handler = None
    unknown_type = NOTHING

    if unknown is dict:
        unknown_handler = lambda val, _: val.copy()
        unknown_unstruct_handler = lambda val: val.copy()
    elif (
        unknown is not NOTHING
        and not passthrough_unknown
        and isinstance(unknown, type)
        and unknown is not TaggedUnionUnknown
        and not _is_unknown_wrapper_type(unknown)
    ):
        unknown_type = unknown
        unknown_handler = converter.get_structure_hook(unknown)
        unknown_unstruct_handler = converter.get_unstructure_hook(unknown)

    if default is not NOTHING:
        default_handler = converter.get_structure_hook(default)

        def structure_default(val: dict, _cl=default, _h=default_handler):
            return _h(val, _cl)

        cl_to_tag = defaultdict(lambda: default)
    else:
        default_handler = None

    forbid_extra_keys = getattr(converter, "forbid_extra_keys", False)

    def structure_unknown(tag: Any, val: dict) -> Any:
        if passthrough_unknown:
            return TaggedUnionUnknown(tag_name, tag, val)
        if unknown_handler is not None:
            return unknown_handler(
                val, unknown_type if unknown_type is not NOTHING else unknown
            )
        result = _invoke_unknown_handler(unknown, tag_name, tag, val)
        if isinstance(result, Mapping):
            return TaggedUnionUnknown(tag_name, tag, result)
        return result

    def structure_tagged_union(
        val: dict,
        _,
        _tag_to_hook=tag_to_hook,
        _tag_name=tag_name,
        _default_handler=default_handler,
        _default=default,
        _unknown=unknown,
        _structure_unknown=structure_unknown,
        _forbid_extra_keys=forbid_extra_keys,
    ) -> union:
        if _tag_name not in val:
            if _default_handler is not None:
                return _default_handler(val, _default)
            return _tag_to_hook[val[_tag_name]](val)

        tag = val[_tag_name]
        try:
            handler = _tag_to_hook[tag]
        except (KeyError, TypeError):
            if _unknown is not NOTHING:
                return _structure_unknown(tag, val)
            if _default_handler is not None:
                if _forbid_extra_keys:
                    val = val.copy()
                    val.pop(_tag_name)
                return _default_handler(val, _default)
            raise

        if _forbid_extra_keys:
            val = val.copy()
            val.pop(_tag_name)
        return handler(val)

    def unstructure_tagged_union(
        val: union,
        _exact_cl_unstruct_hooks=exact_cl_unstruct_hooks,
        _cl_to_tag=cl_to_tag,
        _tag_name=tag_name,
        _unknown=unknown,
        _unknown_type=unknown_type,
        _unknown_unstruct_handler=unknown_unstruct_handler,
    ) -> dict:
        try:
            hook = _exact_cl_unstruct_hooks[val.__class__]
        except KeyError:
            if isinstance(val, TaggedUnionUnknown):
                return dict(val)
            if _unknown is not NOTHING:
                if _unknown_type is not NOTHING and _is_unknown_instance(
                    val, _unknown_type
                ):
                    res = _unknown_unstruct_handler(val)
                    return _restore_unknown(
                        res, _tag_name, _get_unknown_identity(val)
                    )
                if isinstance(val, Mapping):
                    return dict(val)
                identity = _get_unknown_identity(val)
                if identity is not NOTHING:
                    return _restore_unknown(val, _tag_name, identity)
                restored = _restore_unknown(val, _tag_name, NOTHING)
                if restored:
                    return restored
            raise
        res = hook(val)
        res[_tag_name] = _cl_to_tag[val.__class__]
        return res

    converter.register_unstructure_hook(union, unstructure_tagged_union)
    converter.register_structure_hook(union, structure_tagged_union)
    if unknown is not NOTHING:
        converter.register_unstructure_hook(TaggedUnionUnknown, _unstructure_unknown)

    for cl in args:
        tag = tag_generator(cl)
        struct_handler = converter.get_structure_hook(cl)
        unstruct_handler = converter.get_unstructure_hook(cl)

        def structure_union_member(val: dict, _cl=cl, _h=struct_handler) -> cl:
            return _h(val, _cl)

        def unstructure_union_member(val: union, _h=unstruct_handler) -> dict:
            return _h(val)

        tag_to_hook[tag] = structure_union_member
        exact_cl_unstruct_hooks[cl] = unstructure_union_member
        cl_to_tag[cl] = tag


def configure_union_passthrough(
    union: Any, converter: BaseConverter, accept_ints_as_floats: bool = True
) -> None:
    """
    Configure the converter to support validating and passing through unions of the
    provided types and their subsets.

    For example, all mature JSON libraries natively support producing unions of ints,
    floats, Nones, and strings. Using this strategy, a converter can be configured
    to efficiently validate and pass through unions containing these types.

    The most important point is that another library (in this example the JSON
    library) handles producing the union, and the converter is configured to just
    validate it.

    Literals of provided types are also supported, and are checked by value.

    NewTypes of provided types are also supported.

    The strategy is designed to be O(1) in execution time, and independent of the
    ordering of types in the union.

    If the union contains a class and one or more of its subclasses, the subclasses
    will also be included when validating the superclass.

    :param accept_ints_as_floats: When set (the default), if the provided union
        contains both ints and floats, actual unions containing only floats will also accept
        ints. See https://typing.python.org/en/latest/spec/special-types.html#special-cases-for-float-and-complex
        for more information.

    .. versionadded:: 23.2.0
    .. versionchanged:: 25.2.0
        Introduced the `accept_ints_as_floats` parameter.
    .. versionchanged:: 26.2.0
        PEP 695 type aliases are now supported as union members.
    .. versionchanged:: NEXT
        Unions containing Python 3.15+ sentinels defer to sentinel handling,
        matching sentinel names before passing through other values.
    """

    def get_passthrough_base(type: Any) -> Any:
        return get_type_alias_base(type) if is_type_alias(type) else type

    args = {get_passthrough_base(type) for type in union.__args__}

    def make_structure_native_union(exact_type: Any) -> Callable:
        # `exact_type` is likely to be a subset of the entire configured union (`args`).
        literal_values = {
            v for t in exact_type.__args__ if is_literal(t) for v in t.__args__
        }

        # We have no idea what the actual type of `val` will be, so we can't
        # use it blindly with an `in` check since it might not be hashable.
        # So we do an additional check when handling literals.
        # Note: do no use `literal_values` here, since {0, False} gets reduced to {0}
        literal_classes = {
            v.__class__
            for t in exact_type.__args__
            if is_literal(t)
            for v in t.__args__
        }

        non_literal_classes = {
            get_newtype_base(t) or get_passthrough_base(t)
            for t in exact_type.__args__
            if not is_literal(t)
            and ((get_newtype_base(t) or get_passthrough_base(t)) in args)
        }

        # We augment the set of allowed classes with any configured subclasses of
        # the exact subclasses.
        non_literal_classes |= {
            a for a in args if any(is_subclass(a, c) for c in non_literal_classes)
        }

        # We check for spillover - union types not handled by the strategy.
        # If spillover exists and we fail to validate our types, we call
        # further into the converter with the rest.
        spillover = {
            a
            for a in exact_type.__args__
            if (get_newtype_base(a) or get_passthrough_base(a))
            not in non_literal_classes
            and not is_literal(a)
        }

        # By default, when floats are part of the union, accept ints too.
        if (
            accept_ints_as_floats
            and int in args
            and float in args
            and float in non_literal_classes
            and int not in non_literal_classes
        ):
            non_literal_classes.add(int)

        if spillover:
            spillover_type = (
                Union[tuple(spillover)] if len(spillover) > 1 else next(iter(spillover))
            )

            def structure_native_union(
                val: Any,
                _: Any,
                classes=non_literal_classes,
                vals=literal_values,
                converter=converter,
                spillover=spillover_type,
            ) -> exact_type:
                if val.__class__ in literal_classes and val in vals:
                    return val
                if val.__class__ in classes:
                    return val
                return converter.structure(val, spillover)

        else:

            def structure_native_union(
                val: Any, _: Any, classes=non_literal_classes, vals=literal_values
            ) -> exact_type:
                if val.__class__ in literal_classes and val in vals:
                    return val
                if val.__class__ in classes:
                    return val
                raise TypeError(f"{val} ({val.__class__}) not part of {_}")

        return structure_native_union

    def contains_native_union(exact_type: Any) -> bool:
        """Can we handle this type?"""
        if is_union_type(exact_type):
            type_args = set(exact_type.__args__)
            # Sentinel names must be matched before passing through strings.
            if any(is_sentinel(t) for t in type_args):
                return False
            # We special case optionals, since they are very common
            # and are handled a little more efficiently by default.
            if len(type_args) == 2 and type(None) in type_args:
                return False

            literal_classes = {
                lit_arg.__class__
                for t in type_args
                if is_literal(t)
                for lit_arg in t.__args__
            }
            non_literal_types = {
                get_newtype_base(t) or get_passthrough_base(t)
                for t in type_args
                if not is_literal(t)
            }

            return (literal_classes | non_literal_types) & args
        return False

    converter.register_structure_hook_factory(
        contains_native_union, make_structure_native_union
    )
