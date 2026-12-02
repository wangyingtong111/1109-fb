"""This module contains related classes and functions for serialization."""

from __future__ import annotations

import dataclasses
from collections.abc import Callable, Iterable
from functools import partial, partialmethod
from typing import TYPE_CHECKING, Annotated, Any, Literal, TypeAlias, TypeVar, overload

from pydantic_core import PydanticUndefined, core_schema
from pydantic_core.core_schema import SerializationInfo, SerializerFunctionWrapHandler, WhenUsed
from typing_extensions import TypeForm

from . import PydanticUndefinedAnnotation
from ._internal import _decorators
from ._internal._serialization_versions import (
    _ResolvedSerializationVersion,
)
from ._internal._serialization_versions import (
    SerializerVersionRegistry as _SerializerVersionRegistry,
    attach_registry as _attach_registry,
)
from .annotated_handlers import GetCoreSchemaHandler
from .errors import PydanticUserError


@dataclasses.dataclass(frozen=True, slots=True)
class SerializationVersion:
    """Declaration of a single named serialization version.

    A version binds an external contract name to the serializer function that
    produces its payload and to the declared output type used when generating
    the version's JSON schema.

    Attributes:
        name: Unique name used to select the version at serialization and
            schema generation time.
        func: The serializer function producing this version's payload. For
            field and annotation serializers it is a stateless function; for a
            model serializer it receives the model as its first argument.
        return_type: Declared output type of ``func``. Used to generate the
            version's JSON schema. If omitted, it is inferred from the
            function's return annotation.
        mode: ``'plain'`` replaces the default serialization, while ``'wrap'``
            receives a handler that yields the raw validated value.
        when_used: Condition controlling when the serializer is invoked.
    """

    name: str
    func: core_schema.SerializerFunction | core_schema.WrapSerializerFunction
    return_type: TypeForm[Any] = PydanticUndefined  # pyright: ignore[reportAssignmentType]
    mode: Literal['plain', 'wrap'] = 'plain'
    when_used: WhenUsed = 'always'


def _build_versioned_annotation_ser_schema(
    handler: GetCoreSchemaHandler,
    base_schema: core_schema.CoreSchema,
    *,
    registry_default_func: Callable[..., Any],
    default_return_schema: core_schema.CoreSchema | None,
    default_when_used: WhenUsed,
    default_mode: Literal['plain', 'wrap'],
    versions: tuple[SerializationVersion, ...],
) -> core_schema.SerSchema:
    """Build a version-dispatching ser schema for an annotated serializer.

    Annotation serializers are stateless functions, so a single general wrap
    dispatcher can invoke every version directly.  The default serializer is
    preserved in a nested schema to keep its exact native behavior.
    """
    registry = _SerializerVersionRegistry()
    registry.default_return_schema = default_return_schema
    default_info_arg = _decorators.inspect_annotated_serializer(
        registry_default_func, default_mode
    )

    for version in versions:
        return_type = version.return_type
        if return_type is PydanticUndefined:
            return_type = _decorators.get_callable_return_type(
                version.func, localns=handler._get_types_namespace().locals
            )
        version_return_schema = (
            None if return_type is PydanticUndefined else handler.generate_schema(return_type)
        )
        registry.add_version(
            _ResolvedSerializationVersion(
                name=version.name,
                func=version.func,
                return_type=return_type,
                mode=version.mode,
                when_used=version.when_used,
                return_schema=version_return_schema,
            )
        )

    # The nested schema must stay free of the default serializer so that the
    # dispatcher stays the single place that decides which function runs.
    inner_schema = {key: value for key, value in base_schema.items() if key != 'serialization'}

    def _invoke(version: _ResolvedSerializationVersion, value: Any, handler_arg: Any, info: Any) -> Any:
        info_arg = _decorators.inspect_annotated_serializer(version.func, version.mode)
        args: list[Any] = [value]
        if version.mode == 'wrap':
            args.append(handler_arg)
        if info_arg:
            args.append(info)
        return version.func(*args)

    def _invoke_default(value: Any, handler_arg: Any, info: Any) -> Any:
        args: list[Any] = [value]
        if default_mode == 'wrap':
            args.append(handler_arg)
        if default_info_arg:
            args.append(info)
        return registry_default_func(*args)

    def dispatcher(value: Any, handler_arg: Any, info: Any) -> Any:
        version_name = registry.select(info)
        if version_name is None:
            return _invoke_default(value, handler_arg, info)
        return _invoke(registry.versions[version_name], value, handler_arg, info)

    _attach_registry(dispatcher, registry)
    return core_schema.wrap_serializer_function_ser_schema(
        dispatcher,
        info_arg=True,
        schema=inner_schema,
        return_schema=default_return_schema,
        when_used=default_when_used,
    )


@dataclasses.dataclass(slots=True, frozen=True)
class PlainSerializer:
    """Plain serializers use a function to modify the output of serialization.

    This is particularly helpful when you want to customize the serialization for annotated types.
    Consider an input of `list`, which will be serialized into a space-delimited string.

    ```python
    from typing import Annotated

    from pydantic import BaseModel, PlainSerializer

    CustomStr = Annotated[
        list, PlainSerializer(lambda x: ' '.join(x), return_type=str)
    ]

    class StudentModel(BaseModel):
        courses: CustomStr

    student = StudentModel(courses=['Math', 'Chemistry', 'English'])
    print(student.model_dump())
    #> {'courses': 'Math Chemistry English'}
    ```

    Attributes:
        func: The serializer function.
        return_type: The return type for the function. If omitted it will be inferred from the type annotation.
        when_used: Determines when this serializer should be used. Accepts a string with values `'always'`,
            `'unless-none'`, `'json'`, and `'json-unless-none'`. Defaults to 'always'.
        versions: Optional named serialization versions exposed by this annotated type.
    """

    func: core_schema.SerializerFunction
    return_type: TypeForm[Any] = PydanticUndefined  # pyright: ignore[reportAssignmentType]
    when_used: WhenUsed = 'always'
    versions: tuple[SerializationVersion, ...] = ()

    def __get_pydantic_core_schema__(self, source_type: Any, handler: GetCoreSchemaHandler) -> core_schema.CoreSchema:
        """Gets the Pydantic core schema.

        Args:
            source_type: The source type.
            handler: The `GetCoreSchemaHandler` instance.

        Returns:
            The Pydantic core schema.
        """
        schema = handler(source_type)
        if self.return_type is not PydanticUndefined:
            return_type = self.return_type
        else:
            try:
                # Do not pass in globals as the function could be defined in a different module.
                # Instead, let `get_callable_return_type` infer the globals to use, but still pass
                # in locals that may contain a parent/rebuild namespace:
                return_type = _decorators.get_callable_return_type(
                    self.func,
                    localns=handler._get_types_namespace().locals,
                )
            except NameError as e:
                raise PydanticUndefinedAnnotation.from_name_error(e) from e

        return_schema = None if return_type is PydanticUndefined else handler.generate_schema(return_type)
        if self.versions:
            schema['serialization'] = _build_versioned_annotation_ser_schema(
                handler,
                schema,
                registry_default_func=self.func,
                default_return_schema=return_schema,
                default_when_used=self.when_used,
                default_mode='plain',
                versions=self.versions,
            )
        else:
            schema['serialization'] = core_schema.plain_serializer_function_ser_schema(
                function=self.func,
                info_arg=_decorators.inspect_annotated_serializer(self.func, 'plain'),
                return_schema=return_schema,
                when_used=self.when_used,
            )
        return schema


@dataclasses.dataclass(slots=True, frozen=True)
class WrapSerializer:
    """Wrap serializers receive the raw inputs along with a handler function that applies the standard serialization
    logic, and can modify the resulting value before returning it as the final output of serialization.

    For example, here's a scenario in which a wrap serializer transforms timezones to UTC **and** utilizes the existing `datetime` serialization logic.

    ```python
    from datetime import datetime, timezone
    from typing import Annotated, Any

    from pydantic import (
        BaseModel,
        SerializationInfo,
        SerializerFunctionWrapHandler,
        WrapSerializer,
    )

    def convert_to_utc(
        value: Any, handler: SerializerFunctionWrapHandler, info: SerializationInfo
    ):
        # Note that `handler` can actually help serialize the `value` for
        # further custom serialization in case it's a subclass.
        serialized = handler(value)
        if info.mode == 'json':
            return datetime.fromisoformat(serialized).astimezone(timezone.utc)
        else:
            return serialized.astimezone(timezone.utc)

    UTCDatetime = Annotated[datetime, WrapSerializer(convert_to_utc)]

    class EventModel(BaseModel):
        event_datetime: UTCDatetime

    event = EventModel(event_datetime='2024-01-01T07:00:00-08:00')
    print(event.model_dump())
    '''
    {
        'event_datetime': datetime.datetime(
            2024, 1, 1, 15, 0, tzinfo=datetime.timezone.utc
        )
    }
    '''

    print(event.model_dump_json())
    #> {"event_datetime":"2024-01-01T15:00:00Z"}
    ```

    Attributes:
        func: The serializer function to be wrapped.
        return_type: The return type for the function. If omitted it will be inferred from the type annotation.
        when_used: Determines when this serializer should be used. Accepts a string with values `'always'`,
            `'unless-none'`, `'json'`, and `'json-unless-none'`. Defaults to 'always'.
        versions: Optional named serialization versions exposed by this annotated type.
    """

    func: core_schema.WrapSerializerFunction
    return_type: TypeForm[Any] = PydanticUndefined  # pyright: ignore[reportAssignmentType]
    when_used: WhenUsed = 'always'
    versions: tuple[SerializationVersion, ...] = ()

    def __get_pydantic_core_schema__(self, source_type: Any, handler: GetCoreSchemaHandler) -> core_schema.CoreSchema:
        """This method is used to get the Pydantic core schema of the class.

        Args:
            source_type: Source type.
            handler: Core schema handler.

        Returns:
            The generated core schema of the class.
        """
        schema = handler(source_type)
        if self.return_type is not PydanticUndefined:
            return_type = self.return_type
        else:
            try:
                # Do not pass in globals as the function could be defined in a different module.
                # Instead, let `get_callable_return_type` infer the globals to use, but still pass
                # in locals that may contain a parent/rebuild namespace:
                return_type = _decorators.get_callable_return_type(
                    self.func,
                    localns=handler._get_types_namespace().locals,
                )
            except NameError as e:
                raise PydanticUndefinedAnnotation.from_name_error(e) from e

        return_schema = None if return_type is PydanticUndefined else handler.generate_schema(return_type)
        if self.versions:
            schema['serialization'] = _build_versioned_annotation_ser_schema(
                handler,
                schema,
                registry_default_func=self.func,
                default_return_schema=return_schema,
                default_when_used=self.when_used,
                default_mode='wrap',
                versions=self.versions,
            )
        else:
            schema['serialization'] = core_schema.wrap_serializer_function_ser_schema(
                function=self.func,
                info_arg=_decorators.inspect_annotated_serializer(self.func, 'wrap'),
                return_schema=return_schema,
                when_used=self.when_used,
            )
        return schema


if TYPE_CHECKING:
    _Partial: TypeAlias = 'partial[Any] | partialmethod[Any]'

    FieldPlainSerializer: TypeAlias = 'core_schema.SerializerFunction | _Partial'
    """A field serializer method or function in `plain` mode."""

    FieldWrapSerializer: TypeAlias = 'core_schema.WrapSerializerFunction | _Partial'
    """A field serializer method or function in `wrap` mode."""

    FieldSerializer: TypeAlias = 'FieldPlainSerializer | FieldWrapSerializer'
    """A field serializer method or function."""

    _FieldPlainSerializerT = TypeVar('_FieldPlainSerializerT', bound=FieldPlainSerializer)
    _FieldWrapSerializerT = TypeVar('_FieldWrapSerializerT', bound=FieldWrapSerializer)


@overload
def field_serializer(
    field: str,
    /,
    *fields: str,
    mode: Literal['wrap'],
    return_type: TypeForm[Any] = ...,
    when_used: WhenUsed = ...,
    check_fields: bool | None = ...,
    versions: Iterable[SerializationVersion] = ...,
) -> Callable[[_FieldWrapSerializerT], _FieldWrapSerializerT]: ...


@overload
def field_serializer(
    field: str,
    /,
    *fields: str,
    mode: Literal['plain'] = ...,
    return_type: TypeForm[Any] = ...,
    when_used: WhenUsed = ...,
    check_fields: bool | None = ...,
    versions: Iterable[SerializationVersion] = ...,
) -> Callable[[_FieldPlainSerializerT], _FieldPlainSerializerT]: ...


def field_serializer(  # noqa: D417
    field: str,
    /,
    *fields: str,
    mode: Literal['plain', 'wrap'] = 'plain',
    return_type: TypeForm[Any] = PydanticUndefined,  # pyright: ignore[reportArgumentType]
    when_used: WhenUsed = 'always',
    check_fields: bool | None = None,
    versions: Iterable[SerializationVersion] | None = None,
) -> (
    Callable[[_FieldWrapSerializerT], _FieldWrapSerializerT]
    | Callable[[_FieldPlainSerializerT], _FieldPlainSerializerT]
):
    """Decorator that enables custom field serialization.

    In the below example, a field of type `set` is used to mitigate duplication. A `field_serializer` is used to serialize the data as a sorted list.

    ```python
    from pydantic import BaseModel, field_serializer

    class StudentModel(BaseModel):
        name: str = 'Jane'
        courses: set[str]

        @field_serializer('courses', when_used='json')
        def serialize_courses_in_order(self, courses: set[str]):
            return sorted(courses)

    student = StudentModel(courses={'Math', 'Chemistry', 'English'})
    print(student.model_dump_json())
    #> {"name":"Jane","courses":["Chemistry","English","Math"]}
    ```

    See [the usage documentation](../concepts/serialization.md#serializers) for more information.

    Four signatures are supported for the decorated serializer:

    - `(self, value: Any, info: FieldSerializationInfo)`
    - `(self, value: Any, nxt: SerializerFunctionWrapHandler, info: FieldSerializationInfo)`
    - `(value: Any, info: SerializationInfo)`
    - `(value: Any, nxt: SerializerFunctionWrapHandler, info: SerializationInfo)`

    Args:
        *fields: The field names the serializer should apply to.
        mode: The serialization mode.

            - `plain` means the function will be called instead of the default serialization logic,
            - `wrap` means the function will be called with an argument to optionally call the
               default serialization logic.
        return_type: Optional return type for the function, if omitted it will be inferred from the type annotation.
        when_used: Determines the serializer will be used for serialization.
        check_fields: Whether to check that the fields actually exist on the model.
        versions: Optional serialization versions exposed by this field. Each
            :class:`SerializationVersion` binds a named external contract to a
            serializer function and a declared output type. The decorated
            function remains the default (unversioned) serializer.

    Raises:
        PydanticUserError:
            - If the decorator is used without any arguments (at least one field name must be provided).
            - If the provided field names are not strings.
    """
    if callable(field) or isinstance(field, classmethod):
        raise PydanticUserError(
            'The `@field_serializer` decorator cannot be used without arguments, at least one field must be provided. '
            "For example: `@field_serializer('<field_name>', ...)`.",
            code='decorator-missing-arguments',
        )

    fields = field, *fields
    if not all(isinstance(field, str) for field in fields):
        raise PydanticUserError(
            'The provided field names to the `@field_serializer` decorator should be strings. '
            "For example: `@field_serializer('<field_name_1>', '<field_name_2>', ...).`",
            code='decorator-invalid-fields',
        )

    def dec(f: FieldSerializer) -> _decorators.PydanticDescriptorProxy[Any]:
        dec_info = _decorators.FieldSerializerDecoratorInfo(
            fields=fields,
            mode=mode,
            return_type=return_type,
            when_used=when_used,
            check_fields=check_fields,
            versions=tuple(versions) if versions else (),
        )
        return _decorators.PydanticDescriptorProxy(f, dec_info)  # pyright: ignore[reportArgumentType]

    return dec  # pyright: ignore[reportReturnType]


if TYPE_CHECKING:
    # The first argument in the following callables represent the `self` type:

    ModelPlainSerializerWithInfo: TypeAlias = Callable[[Any, SerializationInfo[Any]], Any]
    """A model serializer method with the `info` argument, in `plain` mode."""

    ModelPlainSerializerWithoutInfo: TypeAlias = Callable[[Any], Any]
    """A model serializer method without the `info` argument, in `plain` mode."""

    ModelPlainSerializer: TypeAlias = 'ModelPlainSerializerWithInfo | ModelPlainSerializerWithoutInfo'
    """A model serializer method in `plain` mode."""

    ModelWrapSerializerWithInfo: TypeAlias = Callable[[Any, SerializerFunctionWrapHandler, SerializationInfo[Any]], Any]
    """A model serializer method with the `info` argument, in `wrap` mode."""

    ModelWrapSerializerWithoutInfo: TypeAlias = Callable[[Any, SerializerFunctionWrapHandler], Any]
    """A model serializer method without the `info` argument, in `wrap` mode."""

    ModelWrapSerializer: TypeAlias = 'ModelWrapSerializerWithInfo | ModelWrapSerializerWithoutInfo'
    """A model serializer method in `wrap` mode."""

    ModelSerializer: TypeAlias = 'ModelPlainSerializer | ModelWrapSerializer'

    _ModelPlainSerializerT = TypeVar('_ModelPlainSerializerT', bound=ModelPlainSerializer)
    _ModelWrapSerializerT = TypeVar('_ModelWrapSerializerT', bound=ModelWrapSerializer)


@overload
def model_serializer(f: _ModelPlainSerializerT, /) -> _ModelPlainSerializerT: ...


@overload
def model_serializer(
    *,
    mode: Literal['wrap'],
    when_used: WhenUsed = 'always',
    return_type: TypeForm[Any] = ...,
    versions: Iterable[SerializationVersion] = ...,
) -> Callable[[_ModelWrapSerializerT], _ModelWrapSerializerT]: ...


@overload
def model_serializer(
    *,
    mode: Literal['plain'] = ...,
    when_used: WhenUsed = 'always',
    return_type: TypeForm[Any] = ...,
    versions: Iterable[SerializationVersion] = ...,
) -> Callable[[_ModelPlainSerializerT], _ModelPlainSerializerT]: ...


def model_serializer(  # pyright: ignore[reportInconsistentOverload]
    f: _ModelPlainSerializerT | _ModelWrapSerializerT | None = None,
    /,
    *,
    mode: Literal['plain', 'wrap'] = 'plain',
    when_used: WhenUsed = 'always',
    return_type: TypeForm[Any] = PydanticUndefined,  # pyright: ignore[reportArgumentType]
    versions: Iterable[SerializationVersion] | None = None,
) -> (
    _ModelPlainSerializerT
    | Callable[[_ModelWrapSerializerT], _ModelWrapSerializerT]
    | Callable[[_ModelPlainSerializerT], _ModelPlainSerializerT]
):
    """Decorator that enables custom model serialization.

    This is useful when a model need to be serialized in a customized manner, allowing for flexibility beyond just specific fields.

    An example would be to serialize temperature to the same temperature scale, such as degrees Celsius.

    ```python
    from typing import Literal

    from pydantic import BaseModel, model_serializer

    class TemperatureModel(BaseModel):
        unit: Literal['C', 'F']
        value: int

        @model_serializer()
        def serialize_model(self):
            if self.unit == 'F':
                return {'unit': 'C', 'value': int((self.value - 32) / 1.8)}
            return {'unit': self.unit, 'value': self.value}

    temperature = TemperatureModel(unit='F', value=212)
    print(temperature.model_dump())
    #> {'unit': 'C', 'value': 100}
    ```

    Two signatures are supported for `mode='plain'`, which is the default:

    - `(self)`
    - `(self, info: SerializationInfo)`

    And two other signatures for `mode='wrap'`:

    - `(self, nxt: SerializerFunctionWrapHandler)`
    - `(self, nxt: SerializerFunctionWrapHandler, info: SerializationInfo)`

        See [the usage documentation](../concepts/serialization.md#serializers) for more information.

    Args:
        f: The function to be decorated.
        mode: The serialization mode.

            - `'plain'` means the function will be called instead of the default serialization logic
            - `'wrap'` means the function will be called with an argument to optionally call the default
                serialization logic.
        when_used: Determines when this serializer should be used.
        return_type: The return type for the function. If omitted it will be inferred from the type annotation.
        versions: Optional serialization versions exposed by this model. Each
            :class:`SerializationVersion` binds a named external contract to a
            serializer function and a declared output type. The decorated
            function remains the default (unversioned) serializer.

    Returns:
        The decorator function.
    """

    def dec(f: ModelSerializer) -> _decorators.PydanticDescriptorProxy[Any]:
        dec_info = _decorators.ModelSerializerDecoratorInfo(
            mode=mode,
            return_type=return_type,
            when_used=when_used,
            versions=tuple(versions) if versions else (),
        )
        return _decorators.PydanticDescriptorProxy(f, dec_info)

    if f is None:
        return dec  # pyright: ignore[reportReturnType]
    else:
        return dec(f)  # pyright: ignore[reportReturnType]


AnyType = TypeVar('AnyType')


if TYPE_CHECKING:
    SerializeAsAny = Annotated[AnyType, ...]  # SerializeAsAny[list[str]] will be treated by type checkers as list[str]
    """Annotation used to mark a type as having duck-typing serialization behavior.

    See [usage documentation](../concepts/serialization.md#serializing-with-duck-typing) for more details.
    """
else:

    @dataclasses.dataclass(slots=True)
    class SerializeAsAny:
        """Annotation used to mark a type as having duck-typing serialization behavior.

        See [usage documentation](../concepts/serialization.md#serializing-with-duck-typing) for more details.
        """

        def __class_getitem__(cls, item: Any) -> Any:
            return Annotated[item, SerializeAsAny()]

        def __get_pydantic_core_schema__(
            self, source_type: Any, handler: GetCoreSchemaHandler
        ) -> core_schema.CoreSchema:
            schema = handler(source_type)
            schema_to_update = schema
            while schema_to_update['type'] == 'definitions':
                schema_to_update = schema_to_update.copy()
                schema_to_update = schema_to_update['schema']
            schema_to_update['serialization'] = core_schema.simple_ser_schema('any')
            return schema

        __hash__ = object.__hash__

