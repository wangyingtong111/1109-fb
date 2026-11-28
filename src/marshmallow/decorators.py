"""Decorators for registering schema pre-processing and post-processing methods.
These should be imported from the top-level `marshmallow` module.

Methods decorated with
`pre_load <marshmallow.decorators.pre_load>`, `post_load <marshmallow.decorators.post_load>`,
`pre_dump <marshmallow.decorators.pre_dump>`, `post_dump <marshmallow.decorators.post_dump>`,
and `validates_schema <marshmallow.decorators.validates_schema>` receive
``many`` as a keyword argument. In addition, `pre_load <marshmallow.decorators.pre_load>`,
`post_load <marshmallow.decorators.post_load>`,
and `validates_schema <marshmallow.decorators.validates_schema>` receive
``partial``. If you don't need these arguments, add ``**kwargs`` to your method
signature.


Example: ::

    from marshmallow import (
        Schema,
        pre_load,
        pre_dump,
        post_load,
        validates_schema,
        validates,
        fields,
        ValidationError,
    )


    class UserSchema(Schema):
        email = fields.Str(required=True)
        age = fields.Integer(required=True)

        @post_load
        def lowerstrip_email(self, item, many, **kwargs):
            item["email"] = item["email"].lower().strip()
            return item

        @pre_load(pass_collection=True)
        def remove_envelope(self, data, many, **kwargs):
            namespace = "results" if many else "result"
            return data[namespace]

        @post_dump(pass_collection=True)
        def add_envelope(self, data, many, **kwargs):
            namespace = "results" if many else "result"
            return {namespace: data}

        @validates_schema
        def validate_email(self, data, **kwargs):
            if len(data["email"]) < 3:
                raise ValidationError("Email must be more than 3 characters", "email")

        @validates("age")
        def validate_age(self, data, **kwargs):
            if data < 14:
                raise ValidationError("Too young!")

.. note::
    These decorators only work with instance methods. Class and static
    methods are not supported.

.. warning::
    By default, the invocation order of decorated methods of the same type is
    not guaranteed: they are collected in method-name order. Pass a
    ``depends_on`` argument (a method name or a sequence of method names) to a
    decorator to declare same-group prerequisites that must run first. If you
    need even tighter coupling, put the processing steps in the same method.
"""

from __future__ import annotations

import functools
import typing
from collections import defaultdict
from collections.abc import Sequence

PRE_DUMP = "pre_dump"
POST_DUMP = "post_dump"
PRE_LOAD = "pre_load"
POST_LOAD = "post_load"
VALIDATES = "validates"
VALIDATES_SCHEMA = "validates_schema"


class MarshmallowHook:
    __marshmallow_hook__: dict[str, list[tuple[bool, typing.Any]]] | None = None


def validates(
    *field_names: str,
    depends_on: str | Sequence[str] | None = None,
) -> typing.Callable[..., typing.Any]:
    """Register a validator method for field(s).

    :param field_names: Names of the fields that the method validates.
    :param depends_on: Name (or names) of another hook method of the same
        group that must run before this one.

    .. versionchanged:: 4.0.0 Accepts multiple field names as positional arguments.
    .. versionchanged:: 4.0.0 Decorated methods receive ``data_key`` as a keyword argument.
    .. versionchanged:: 4.5.0 Add the ``depends_on`` parameter.
    """
    return set_hook(
        None, VALIDATES, field_names=field_names, depends_on=depends_on
    )


def validates_schema(
    fn: typing.Callable[..., typing.Any] | None = None,
    *,
    pass_collection: bool = False,
    pass_original: bool = False,
    skip_on_field_errors: bool = True,
    depends_on: str | Sequence[str] | None = None,
) -> typing.Callable[..., typing.Any]:
    """Register a schema-level validator.

    By default it receives a single object at a time, transparently handling the ``many``
    argument passed to the `Schema <marshmallow.Schema>`'s :func:`~marshmallow.Schema.validate` call.
    If ``pass_collection=True``, the raw data (which may be a collection) is passed.

    If ``pass_original=True``, the original data (before unmarshalling) will be passed as
    an additional argument to the method.

    If ``skip_on_field_errors=True``, this validation method will be skipped whenever
    validation errors have been detected when validating fields.

    .. versionchanged:: 3.0.0b1 ``skip_on_field_errors`` defaults to `True`.
    .. versionchanged:: 3.0.0 ``partial`` and ``many`` are always passed as keyword arguments to
        the decorated method.
    .. versionchanged:: 4.0.0 ``unknown`` is passed as a keyword argument to the decorated method.
    .. versionchanged:: 4.0.0 ``pass_many`` is renamed to ``pass_collection``.
    .. versionchanged:: 4.0.0 ``pass_collection``, ``pass_original``, and ``skip_on_field_errors``
        are keyword-only arguments.
    .. versionchanged:: 4.5.0 Add the ``depends_on`` parameter to control the
        invocation order of hooks of the same type.
    """
    return set_hook(
        fn,
        VALIDATES_SCHEMA,
        many=pass_collection,
        pass_original=pass_original,
        skip_on_field_errors=skip_on_field_errors,
        depends_on=depends_on,
    )


def pre_dump(
    fn: typing.Callable[..., typing.Any] | None = None,
    *,
    pass_collection: bool = False,
    depends_on: str | Sequence[str] | None = None,
) -> typing.Callable[..., typing.Any]:
    """Register a method to invoke before serializing an object. The method
    receives the object to be serialized and returns the processed object.

    By default it receives a single object at a time, transparently handling the ``many``
    argument passed to the `Schema <marshmallow.Schema>`'s :func:`~marshmallow.Schema.dump` call.
    If ``pass_collection=True``, the raw data (which may be a collection) is passed.

    .. versionchanged:: 3.0.0 ``many`` is always passed as a keyword argument to the decorated method.
    .. versionchanged:: 4.0.0 ``pass_many`` is renamed to ``pass_collection``.
    .. versionchanged:: 4.0.0 ``pass_collection`` is a keyword-only argument.
    .. versionchanged:: 4.5.0 Add the ``depends_on`` parameter to control the
        invocation order of hooks of the same type.
    """
    return set_hook(fn, PRE_DUMP, many=pass_collection, depends_on=depends_on)


def post_dump(
    fn: typing.Callable[..., typing.Any] | None = None,
    *,
    pass_collection: bool = False,
    pass_original: bool = False,
    depends_on: str | Sequence[str] | None = None,
) -> typing.Callable[..., typing.Any]:
    """Register a method to invoke after serializing an object. The method
    receives the serialized object and returns the processed object.

    By default it receives a single object at a time, transparently handling the ``many``
    argument passed to the `Schema <marshmallow.Schema>`'s :func:`~marshmallow.Schema.dump` call.
    If ``pass_collection=True``, the raw data (which may be a collection) is passed.

    If ``pass_original=True``, the original data (before serializing) will be passed as
    an additional argument to the method.

    .. versionchanged:: 3.0.0 ``many`` is always passed as a keyword argument to the decorated method.
    .. versionchanged:: 4.0.0 ``pass_many`` is renamed to ``pass_collection``.
    .. versionchanged:: 4.0.0 ``pass_collection`` and ``pass_original`` are keyword-only arguments.
    .. versionchanged:: 4.5.0 Add the ``depends_on`` parameter to control the
        invocation order of hooks of the same type.
    """
    return set_hook(
        fn,
        POST_DUMP,
        many=pass_collection,
        pass_original=pass_original,
        depends_on=depends_on,
    )


def pre_load(
    fn: typing.Callable[..., typing.Any] | None = None,
    *,
    pass_collection: bool = False,
    depends_on: str | Sequence[str] | None = None,
) -> typing.Callable[..., typing.Any]:
    """Register a method to invoke before deserializing an object. The method
    receives the data to be deserialized and returns the processed data.

    By default it receives a single object at a time, transparently handling the ``many``
    argument passed to the `Schema <marshmallow.Schema>`'s :func:`~marshmallow.Schema.load` call.
    If ``pass_collection=True``, the raw data (which may be a collection) is passed.

    .. versionchanged:: 3.0.0 ``partial`` and ``many`` are always passed as keyword arguments to
        the decorated method.
    .. versionchanged:: 4.0.0 ``pass_many`` is renamed to ``pass_collection``.
    .. versionchanged:: 4.0.0 ``pass_collection`` is a keyword-only argument.
    .. versionchanged:: 4.0.0 ``unknown`` is passed as a keyword argument to the decorated method.
    .. versionchanged:: 4.5.0 Add the ``depends_on`` parameter to control the
        invocation order of hooks of the same type.
    """
    return set_hook(fn, PRE_LOAD, many=pass_collection, depends_on=depends_on)


def post_load(
    fn: typing.Callable[..., typing.Any] | None = None,
    *,
    pass_collection: bool = False,
    pass_original: bool = False,
    depends_on: str | Sequence[str] | None = None,
) -> typing.Callable[..., typing.Any]:
    """Register a method to invoke after deserializing an object. The method
    receives the deserialized data and returns the processed data.

    By default it receives a single object at a time, transparently handling the ``many``
    argument passed to the `Schema <marshmallow.Schema>`'s :func:`~marshmallow.Schema.load` call.
    If ``pass_collection=True``, the raw data (which may be a collection) is passed.

    If ``pass_original=True``, the original data (before deserializing) will be passed as
    an additional argument to the method.

    .. versionchanged:: 3.0.0 ``partial`` and ``many`` are always passed as keyword arguments to
        the decorated method.
    .. versionchanged:: 4.0.0 ``pass_many`` is renamed to ``pass_collection``.
    .. versionchanged:: 4.0.0 ``pass_collection`` and ``pass_original`` are keyword-only arguments.
    .. versionchanged:: 4.0.0 ``unknown`` is passed as a keyword argument to the decorated method.
    .. versionchanged:: 4.5.0 Add the ``depends_on`` parameter to control the
        invocation order of hooks of the same type.
    """
    return set_hook(
        fn,
        POST_LOAD,
        many=pass_collection,
        pass_original=pass_original,
        depends_on=depends_on,
    )


def set_hook(
    fn: typing.Callable[..., typing.Any] | None,
    tag: str,
    *,
    many: bool = False,
    depends_on: str | Sequence[str] | None = None,
    **kwargs: typing.Any,
) -> typing.Callable[..., typing.Any]:
    """Mark decorated function as a hook to be picked up later.
    You should not need to use this method directly.

    .. note::
        Currently only works with functions and instance methods. Class and
        static methods are not supported.

    :return: Decorated function if supplied, else this decorator with its args
        bound.
    """
    # Allow using this as either a decorator or a decorator factory.
    if fn is None:
        return functools.partial(
            set_hook, tag=tag, many=many, depends_on=depends_on, **kwargs
        )

    # Set a __marshmallow_hook__ attribute instead of wrapping in some class,
    # because I still want this to end up as a normal (unbound) method.
    function = typing.cast("MarshmallowHook", fn)
    try:
        hook_config = function.__marshmallow_hook__
    except AttributeError:
        function.__marshmallow_hook__ = hook_config = defaultdict(list)
    # Also save the kwargs for the tagged function on
    # __marshmallow_hook__, keyed by <tag>. Normalize depends_on to a tuple
    # of prerequisite method names so the metaclass can order the hooks.
    if isinstance(depends_on, str):
        kwargs["depends_on"] = (depends_on,)
    elif depends_on is not None:
        kwargs["depends_on"] = tuple(depends_on)
    if hook_config is not None:
        hook_config[tag].append((many, kwargs))

    return fn
