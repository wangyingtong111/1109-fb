"""Tests for versioned, stable JSON Schema definition naming.

These tests cover the developer-portal scenario where several complete contract versions
(each with a recursive ``Box``) are exported into one public document. The public versioned
names must be recomputable from the original version identifiers, while every recursive and
repeated ``$ref`` keeps pointing at the actual schema of the selected model.
"""

from __future__ import annotations

import json
from typing import Generic, TypeVar

import pytest

from pydantic import BaseModel, computed_field
from pydantic.json_schema import (
    DEFAULT_REF_TEMPLATE,
    JsonSchemaModelBinding,
    JsonSchemaNameConflictError,
    JsonSchemaVersion,
    JsonSchemaVersionDocument,
    VersionedJsonSchemaNaming,
    compute_versioned_def_name,
    find_unresolved_json_schema_refs,
    merge_versioned_json_schemas,
    models_json_schema,
    versioned_models_json_schema,
)


class V1Box(BaseModel):
    item: int
    children: list[V1Box] = []


class V2Box(BaseModel):
    item: str
    children: list[V2Box] = []


def _two_versions() -> list[JsonSchemaVersion]:
    return [
        JsonSchemaVersion('V1', [JsonSchemaModelBinding(V1Box, name='Box')]),
        JsonSchemaVersion('V2', [JsonSchemaModelBinding(V2Box, name='Box')]),
    ]


def test_compute_versioned_def_name_is_recomputable() -> None:
    assert compute_versioned_def_name('V1', 'Box') == 'V1.Box'
    assert compute_versioned_def_name('V2', 'Box', separator='_') == 'V2_Box'
    assert compute_versioned_def_name('V1', 'Box', mode='validation') == 'V1.Box-Input'
    assert compute_versioned_def_name('V1', 'Box', mode='serialization') == 'V1.Box-Output'

    with pytest.raises(Exception):
        compute_versioned_def_name('', 'Box')
    with pytest.raises(Exception):
        compute_versioned_def_name('V1', '')


def test_versioned_export_lists_both_recursive_boxes_with_stable_names() -> None:
    roots, schema = versioned_models_json_schema(_two_versions())
    defs = schema['$defs']

    assert sorted(defs) == ['V1.Box', 'V2.Box']
    assert defs['V1.Box']['properties']['item']['type'] == 'integer'
    assert defs['V2.Box']['properties']['item']['type'] == 'string'

    v1_children = defs['V1.Box']['properties']['children']
    v2_children = defs['V2.Box']['properties']['children']
    assert v1_children['items']['$ref'] == '#/$defs/V1.Box'
    assert v2_children['items']['$ref'] == '#/$defs/V2.Box'

    # The fixed report names replace the internal class names as titles too.
    assert defs['V1.Box']['title'] == 'Box'
    assert defs['V2.Box']['title'] == 'Box'

    assert roots[(V1Box, 'validation')] == {'$ref': '#/$defs/V1.Box'}
    assert roots[(V2Box, 'validation')] == {'$ref': '#/$defs/V2.Box'}

    assert find_unresolved_json_schema_refs(schema) == []
    assert find_unresolved_json_schema_refs(json.loads(json.dumps(schema))) == []


def test_versioned_names_do_not_depend_on_generation_order() -> None:
    _, first = versioned_models_json_schema(_two_versions())
    _, reversed_doc = versioned_models_json_schema(list(reversed(_two_versions())))

    assert sorted(reversed_doc['$defs']) == ['V1.Box', 'V2.Box']
    assert reversed_doc['$defs']['V1.Box']['properties']['children']['items']['$ref'] == '#/$defs/V1.Box'
    assert reversed_doc['$defs']['V2.Box']['properties']['children']['items']['$ref'] == '#/$defs/V2.Box'
    assert {k: v for k, v in first['$defs'].items()} == reversed_doc['$defs']


def test_versioned_generic_box_parametrizations_keep_their_own_subtrees() -> None:
    T = TypeVar('T')

    class Box(BaseModel, Generic[T]):
        value: T
        children: list[Box[T]] = []

    versions = [
        JsonSchemaVersion('V1', [JsonSchemaModelBinding(Box[int], name='Box')]),
        JsonSchemaVersion('V2', [JsonSchemaModelBinding(Box[str], name='Box')]),
    ]
    _, schema = versioned_models_json_schema(versions)
    defs = schema['$defs']

    assert sorted(defs) == ['V1.Box', 'V2.Box']
    assert defs['V1.Box']['properties']['value']['type'] == 'integer'
    assert defs['V2.Box']['properties']['value']['type'] == 'string'
    assert defs['V1.Box']['properties']['children']['items']['$ref'] == '#/$defs/V1.Box'
    assert defs['V2.Box']['properties']['children']['items']['$ref'] == '#/$defs/V2.Box'
    assert find_unresolved_json_schema_refs(schema) == []


def test_versioned_validation_and_serialization_keep_their_own_keys() -> None:
    class OutContract(BaseModel):
        raw: int

        @computed_field
        @property
        def doubled(self) -> int:
            return self.raw * 2

    versions = [
        JsonSchemaVersion(
            'V1',
            [
                JsonSchemaModelBinding(OutContract, mode='validation', name='Out'),
                JsonSchemaModelBinding(OutContract, mode='serialization', name='Out'),
            ],
        )
    ]
    roots, schema = versioned_models_json_schema(versions)
    defs = schema['$defs']

    validation_key = 'V1.Out-Input'
    serialization_key = 'V1.Out-Output'
    assert set(defs) == {validation_key, serialization_key}
    assert 'doubled' not in defs[validation_key]['properties']
    assert 'doubled' in defs[serialization_key]['properties']
    assert roots[(OutContract, 'validation')]['$ref'] == f'#/$defs/{validation_key}'
    assert roots[(OutContract, 'serialization')]['$ref'] == f'#/$defs/{serialization_key}'
    assert find_unresolved_json_schema_refs(schema) == []


def test_defs_namer_hook_works_directly_with_models_json_schema() -> None:
    def namer(core_ref: str, mode: str) -> str | None:
        if core_ref.endswith('V1Box') or '.V1Box:' in core_ref:
            return 'V1.Box'
        if core_ref.endswith('V2Box') or '.V2Box:' in core_ref:
            return 'V2.Box'
        return None

    roots, schema = models_json_schema(
        [(V1Box, 'validation'), (V2Box, 'validation')], defs_namer=namer
    )
    assert sorted(schema['$defs']) == ['V1.Box', 'V2.Box']
    assert schema['$defs']['V1.Box']['properties']['children']['items']['$ref'] == '#/$defs/V1.Box'
    assert schema['$defs']['V2.Box']['properties']['children']['items']['$ref'] == '#/$defs/V2.Box'
    assert roots[(V1Box, 'validation')] == {'$ref': '#/$defs/V1.Box'}
    assert find_unresolved_json_schema_refs(schema) == []

    single = V1Box.model_json_schema(defs_namer=lambda ref, mode: 'Report.Box')
    assert single['$defs']['Report.Box']['properties']['children']['items']['$ref'] == '#/$defs/Report.Box'


def test_plain_single_model_schema_keeps_existing_behavior() -> None:
    schema = V1Box.model_json_schema()
    assert sorted(schema['$defs']) == ['V1Box']
    assert schema['$defs']['V1Box']['properties']['children']['items']['$ref'] == '#/$defs/V1Box'

    _, multi = models_json_schema([(V1Box, 'validation')])
    assert sorted(multi['$defs']) == ['V1Box']
    assert multi['$defs']['V1Box']['properties']['children']['items']['$ref'] == '#/$defs/V1Box'


def test_merge_versioned_documents_produces_same_public_document() -> None:
    documents = [
        JsonSchemaVersionDocument('V1', V1Box.model_json_schema(), name='Box'),
        JsonSchemaVersionDocument('V2', V2Box.model_json_schema(), name='Box'),
    ]
    merged = merge_versioned_json_schemas(documents)
    defs = merged['$defs']

    assert sorted(defs) == ['V1.Box', 'V2.Box']
    assert defs['V1.Box']['properties']['item']['type'] == 'integer'
    assert defs['V2.Box']['properties']['item']['type'] == 'string'
    assert defs['V1.Box']['properties']['children']['items']['$ref'] == '#/$defs/V1.Box'
    assert defs['V2.Box']['properties']['children']['items']['$ref'] == '#/$defs/V2.Box'
    assert find_unresolved_json_schema_refs(merged) == []

    # The independently generated input documents are not mutated by the merge.
    assert list(documents[0].schema['$defs']) == ['V1Box']
    assert (
        documents[0].schema['$defs']['V1Box']['properties']['children']['items']['$ref']
        == '#/$defs/V1Box'
    )


def test_merge_handles_unpacked_root_schema_without_definitions() -> None:
    class Plain(BaseModel):
        value: int

    merged = merge_versioned_json_schemas(
        [JsonSchemaVersionDocument('V9', Plain.model_json_schema(), name='Plain')]
    )
    assert sorted(merged['$defs']) == ['V9.Plain']
    assert merged['$defs']['V9.Plain']['properties']['value']['type'] == 'integer'
    assert find_unresolved_json_schema_refs(merged) == []


def test_merge_preserves_custom_and_external_references() -> None:
    document = {
        '$defs': {
            'Extra': {'$ref': 'https://example.com/schemas/Extra.json'},
            'Root': {
                'type': 'object',
                'properties': {'extra': {'$ref': '#/$defs/Extra'}},
            },
        }
    }
    merged = merge_versioned_json_schemas(
        [JsonSchemaVersionDocument('V1', document, name='Root', root_def='Root')]
    )
    assert merged['$defs']['V1.Root']['properties']['extra']['$ref'] == '#/$defs/V1.Extra'
    assert merged['$defs']['V1.Extra']['$ref'] == 'https://example.com/schemas/Extra.json'
    assert find_unresolved_json_schema_refs(merged) == []


def test_generation_keeps_custom_schema_extra_declarations() -> None:
    class CustomBox(BaseModel):
        item: int
        children: list[CustomBox] = []

        @classmethod
        def __get_pydantic_json_schema__(cls, core_schema, handler):
            schema = handler(core_schema)
            schema['properties']['partner'] = {'$ref': 'https://example.com/Partner.json'}
            schema['$defs'] = {'CustomNote': {'type': 'string'}}
            return schema

    _, schema = versioned_models_json_schema(
        [JsonSchemaVersion('V1', [JsonSchemaModelBinding(CustomBox, name='Box')])]
    )
    box = schema['$defs']['V1.Box']
    assert box['properties']['children']['items']['$ref'] == '#/$defs/V1.Box'
    assert box['properties']['partner']['$ref'] == 'https://example.com/Partner.json'
    assert box['$defs']['CustomNote'] == {'type': 'string'}
    assert find_unresolved_json_schema_refs(schema) == []


def test_policy_collision_between_distinct_models_is_explicit() -> None:
    with pytest.raises(JsonSchemaNameConflictError) as exc_info:
        VersionedJsonSchemaNaming(
            [
                JsonSchemaVersion('V1', [JsonSchemaModelBinding(V1Box, name='Box')]),
                JsonSchemaVersion('V1', [JsonSchemaModelBinding(V2Box, name='Box')]),
            ]
        )
    assert 'V1.Box' in str(exc_info.value)
    assert exc_info.value.conflicts


def test_raw_namer_collision_is_reported_by_generator() -> None:
    with pytest.raises(JsonSchemaNameConflictError) as exc_info:
        models_json_schema(
            [(V1Box, 'validation'), (V2Box, 'validation')],
            defs_namer=lambda core_ref, mode: 'SameName',
        )
    assert 'SameName' in exc_info.value.conflicts


def test_merge_collision_between_distinct_schemas_is_explicit() -> None:
    with pytest.raises(JsonSchemaNameConflictError) as exc_info:
        merge_versioned_json_schemas(
            [
                JsonSchemaVersionDocument('V1', V1Box.model_json_schema(), name='Box'),
                JsonSchemaVersionDocument('V1', V2Box.model_json_schema(), name='Box'),
            ]
        )
    assert 'V1.Box' in exc_info.value.conflicts


def test_invalid_namer_name_is_rejected() -> None:
    with pytest.raises(Exception, match='JSON Pointer'):
        models_json_schema([(V1Box, 'validation')], defs_namer=lambda ref, mode: 'bad/name')


def test_find_unresolved_refs_detects_dangling_reference() -> None:
    schema = {'$defs': {'Box': {'properties': {'child': {'$ref': '#/$defs/Missing'}}}}}
    assert find_unresolved_json_schema_refs(schema) == ['#/$defs/Missing']
    assert find_unresolved_json_schema_refs({'$defs': {'Box': {}}}) == []
    assert find_unresolved_json_schema_refs({'properties': {'x': {'$ref': 'https://example.com/x'}}}) == []


def test_custom_ref_template_still_respected_with_namer() -> None:
    roots, schema = versioned_models_json_schema(
        _two_versions(), ref_template=DEFAULT_REF_TEMPLATE
    )
    assert roots[(V1Box, 'validation')]['$ref'] == '#/$defs/V1.Box'
    assert find_unresolved_json_schema_refs(schema) == []
