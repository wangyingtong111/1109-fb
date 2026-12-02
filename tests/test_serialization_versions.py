"""Tests for versioned serialization.

A single model can be serialized according to several external contracts
("versions"). The same validated data is emitted through different serializers
selected by the ``version`` argument (or serialization context), and each
version has a JSON schema matching its *declared* output type.
"""

from typing import Annotated, Optional, Union

import pytest

from pydantic import (
    BaseModel,
    PlainSerializer,
    SerializationInfo,
    SerializationVersion,
    TypeAdapter,
    WrapSerializer,
    field_serializer,
    model_serializer,
)
from pydantic.errors import PydanticUserError


def short_page(value: int, info: SerializationInfo) -> str:
    return f'P-{value}'


def structured_page(value: int, info: SerializationInfo) -> dict[str, int]:
    return {'page': value}


class Report(BaseModel):
    page: int

    @field_serializer(
        'page',
        versions=(
            SerializationVersion('short', short_page, return_type=str),
            SerializationVersion('structured', structured_page, return_type=dict[str, int]),
        ),
    )
    def serialize_page(self, value: int, info: SerializationInfo) -> str:
        return f'P-{value}'


def test_field_serializer_version_sequence():
    report = Report(page=7)

    # short -> structured -> short must be independent and repeatable.
    assert report.model_dump(version='short') == {'page': 'P-7'}
    assert report.model_dump(version='structured') == {'page': {'page': 7}}
    assert report.model_dump(version='short') == {'page': 'P-7'}


def test_field_serializer_default_is_unchanged():
    report = Report(page=7)
    assert report.model_dump() == {'page': 'P-7'}
    assert report.model_dump_json() == '{"page":"P-7"}'


def test_field_serializer_version_json():
    report = Report(page=7)
    assert report.model_dump_json(version='structured') == '{"page":{"page":7}}'
    assert report.model_dump_json(version='short') == '{"page":"P-7"}'


def test_version_selected_through_context():
    report = Report(page=7)
    assert report.model_dump(context={'serialization_version': 'structured'}) == {'page': {'page': 7}}
    # Legacy context key is honoured for backwards compatibility.
    assert report.model_dump(context={'version': 'structured'}) == {'page': {'page': 7}}


def test_unknown_version_falls_back_to_default():
    report = Report(page=7)
    assert report.model_dump(version='does-not-exist') == {'page': 'P-7'}


def test_versioned_json_schemas_match_declared_types():
    short_schema = Report.model_json_schema(version='short')
    structured_schema = Report.model_json_schema(version='structured')

    assert short_schema['properties']['page'] == {'title': 'Page', 'type': 'string'}
    assert structured_schema['properties']['page'] == {
        'title': 'Page',
        'type': 'object',
        'additionalProperties': {'type': 'integer'},
    }


def test_versioned_dump_emits_no_type_warnings():
    import warnings

    report = Report(page=7)
    with warnings.catch_warnings():
        warnings.simplefilter('error')
        report.model_dump(version='structured')
        report.model_dump_json(version='structured')


def test_repeated_old_version_uses_cache_without_clearing_state():
    report = Report(page=7)
    report.model_dump(version='structured')
    report.model_dump(version='short')
    cached = type(report).__pydantic_serializer_versions_cache__
    # Re-emitting the older version reuses its cached serializer.
    assert 'short' in cached and 'structured' in cached
    assert report.model_dump(version='short') == {'page': 'P-7'}


def test_duplicate_version_name_raises():
    with pytest.raises(PydanticUserError, match='Duplicate serialization version'):

        class BadModel(BaseModel):
            page: int

            @field_serializer(
                'page',
                versions=(
                    SerializationVersion('v', short_page, return_type=str),
                    SerializationVersion('v', structured_page, return_type=dict[str, int]),
                ),
            )
            def serialize_page(self, value: int, info: SerializationInfo) -> str:
                return f'P-{value}'


def test_versioned_element_in_list_optional_and_union():
    page = Annotated[
        int,
        PlainSerializer(
            short_page,
            return_type=str,
            versions=(
                SerializationVersion('short', short_page, return_type=str),
                SerializationVersion('structured', structured_page, return_type=dict[str, int]),
            ),
        ),
    ]

    class Container(BaseModel):
        pages: list[page]
        maybe: Optional[page] = None
        mixed: Union[page, str] = 7

    container = Container(pages=[7, 8], maybe=9, mixed=7)

    assert container.model_dump(version='short') == {
        'pages': ['P-7', 'P-8'],
        'maybe': 'P-9',
        'mixed': 'P-7',
    }
    assert container.model_dump(version='structured') == {
        'pages': [{'page': 7}, {'page': 8}],
        'maybe': {'page': 9},
        'mixed': {'page': 7},
    }

    schema = Container.model_json_schema(version='structured')
    assert schema['properties']['pages']['items'] == {
        'type': 'object',
        'additionalProperties': {'type': 'integer'},
    }
    assert {'type': 'object', 'additionalProperties': {'type': 'integer'}} in schema['properties']['maybe']['anyOf']


def test_type_adapter_versioned_dump_and_schema():
    page = Annotated[
        int,
        PlainSerializer(
            short_page,
            return_type=str,
            versions=(
                SerializationVersion('short', short_page, return_type=str),
                SerializationVersion('structured', structured_page, return_type=dict[str, int]),
            ),
        ),
    ]
    adapter = TypeAdapter(page)

    assert adapter.dump_python(7) == 'P-7'
    assert adapter.dump_python(7, version='structured') == {'page': 7}
    assert adapter.dump_json(7, version='structured') == b'{"page":7}'
    assert adapter.json_schema(mode='serialization', version='structured') == {
        'type': 'object',
        'additionalProperties': {'type': 'integer'},
    }


def test_unversioned_custom_serializer_keeps_compatibility_path():
    class Legacy(BaseModel):
        x: int

        @field_serializer('x')
        def serialize_x(self, value: int, info: SerializationInfo) -> str:
            return f'legacy-{value}'

    assert Legacy(x=1).model_dump() == {'x': 'legacy-1'}
    assert Legacy.model_json_schema(mode='serialization')['properties']['x'] == {
        'title': 'X',
        'type': 'string',
    }


def test_model_serializer_versions():
    def short_payload(model: 'ModelReport', info: SerializationInfo) -> dict[str, str]:
        return {'page': f'P-{model.page}'}

    def structured_payload(
        model: 'ModelReport', info: SerializationInfo
    ) -> dict[str, dict[str, int]]:
        return {'page': {'page': model.page}}

    class ModelReport(BaseModel):
        page: int

        @model_serializer(
            versions=(
                SerializationVersion('short', short_payload, return_type=dict[str, str]),
                SerializationVersion(
                    'structured',
                    structured_payload,
                    return_type=dict[str, dict[str, int]],
                ),
            )
        )
        def default_payload(self) -> dict[str, str]:
            return {'page': f'P-{self.page}'}

    report = ModelReport(page=7)
    assert report.model_dump() == {'page': 'P-7'}
    assert report.model_dump(version='short') == {'page': 'P-7'}
    assert report.model_dump(version='structured') == {'page': {'page': 7}}

    structured_schema = ModelReport.model_json_schema(version='structured')
    assert structured_schema == {
        'type': 'object',
        'additionalProperties': {
            'type': 'object',
            'additionalProperties': {'type': 'integer'},
        },
    }


def test_schema_generation_does_not_invoke_serializer():
    calls = []

    def tracked_short(value: int, info: SerializationInfo) -> str:
        calls.append(value)
        return f'P-{value}'

    class Tracked(BaseModel):
        page: int

        @field_serializer(
            'page',
            versions=(SerializationVersion('short', tracked_short, return_type=str),),
        )
        def serialize_page(self, value: int, info: SerializationInfo) -> str:
            calls.append(value)
            return f'P-{value}'

    Tracked.model_json_schema(version='short')
    assert calls == []


def test_business_validation_is_shared_across_versions():
    # The field is still validated as an int regardless of the output version.
    with pytest.raises(Exception):
        Report(page='not-an-int')
    assert Report(page=7).page == 7


def test_wrap_version_receives_raw_value_handler():
    def short(value: int, info: SerializationInfo) -> str:
        return f'P-{value}'

    def structured_wrap(
        value: int, handler, info: SerializationInfo
    ) -> dict[str, int]:
        # `handler` yields the raw validated value, not the default string output.
        return {'page': handler(value)}

    class WrapReport(BaseModel):
        page: int

        @field_serializer(
            'page',
            versions=(
                SerializationVersion('short', short, return_type=str),
                SerializationVersion(
                    'structured',
                    structured_wrap,
                    return_type=dict[str, int],
                    mode='wrap',
                ),
            ),
        )
        def default_serialize(self, value: int, info: SerializationInfo) -> str:
            return f'P-{value}'

    report = WrapReport(page=7)
    import warnings

    with warnings.catch_warnings():
        warnings.simplefilter('error')
        assert report.model_dump(version='structured') == {'page': {'page': 7}}
    assert report.model_dump(version='short') == {'page': 'P-7'}


def test_annotated_wrap_serializer_versions():
    def short_wrap(value: int, handler, info: SerializationInfo) -> str:
        return f'P-{handler(value)}'

    def structured_wrap(
        value: int, handler, info: SerializationInfo
    ) -> dict[str, int]:
        return {'page': handler(value)}

    page = Annotated[
        int,
        WrapSerializer(
            short_wrap,
            return_type=str,
            versions=(
                SerializationVersion('short', short_wrap, return_type=str, mode='wrap'),
                SerializationVersion(
                    'structured',
                    structured_wrap,
                    return_type=dict[str, int],
                    mode='wrap',
                ),
            ),
        ),
    ]

    class WrapContainer(BaseModel):
        pages: list[page]

    container = WrapContainer(pages=[7, 8])
    assert container.model_dump(version='short') == {'pages': ['P-7', 'P-8']}
    assert container.model_dump(version='structured') == {
        'pages': [{'page': 7}, {'page': 8}]
    }


def test_when_used_unless_none_skips_none_values():
    class OptionalReport(BaseModel):
        page: Optional[int] = None

        @field_serializer(
            'page',
            when_used='unless-none',
            versions=(
                SerializationVersion(
                    'short',
                    lambda v, info: f'P-{v}',
                    return_type=str,
                    when_used='unless-none',
                ),
                SerializationVersion(
                    'structured',
                    structured_page,
                    return_type=dict[str, int],
                    when_used='unless-none',
                ),
            ),
        )
        def serialize_page(self, value, info) -> str:
            return f'P-{value}'

    assert OptionalReport().model_dump(version='structured') == {'page': None}
    assert OptionalReport(page=7).model_dump(version='structured') == {'page': {'page': 7}}
