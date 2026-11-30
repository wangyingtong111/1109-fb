from __future__ import annotations

import pytest

from marshmallow import Schema, ValidationError, fields, validate, validates_schema


def test_validated_default_uses_field_conversion_and_validation():
    class ItemSchema(Schema):
        quantity = fields.Int(
            load_default=lambda: "0",
            validate_default=True,
            validate=validate.Range(min=1),
        )

    with pytest.raises(ValidationError) as excinfo:
        ItemSchema().load({})

    assert excinfo.value.messages == {
        "quantity": ["Must be greater than or equal to 1."]
    }


def test_validated_default_is_converted():
    class ItemSchema(Schema):
        quantity = fields.Int(
            load_default=lambda: "2",
            validate_default=True,
            validate=validate.Range(min=1),
        )

    result = ItemSchema().load({})

    assert result == {"quantity": 2}
    assert isinstance(result["quantity"], int)


def test_default_validation_is_opt_in():
    class ItemSchema(Schema):
        quantity = fields.Int(
            load_default=lambda: "0",
            validate=validate.Range(min=1),
        )

    assert ItemSchema().load({}) == {"quantity": "0"}


def test_partial_load_does_not_run_validated_default():
    calls = 0

    def get_default():
        nonlocal calls
        calls += 1
        return "2"

    class ItemSchema(Schema):
        name = fields.Str()
        quantity = fields.Int(load_default=get_default, validate_default=True)

    assert ItemSchema().load({"name": "updated"}, partial=True) == {"name": "updated"}
    assert calls == 0


@pytest.mark.parametrize(
    ("allow_none", "expected"),
    [(False, {"quantity": ["Field may not be null."]}), (True, {"quantity": None})],
)
def test_explicit_null_still_uses_allow_none(allow_none, expected):
    class ItemSchema(Schema):
        quantity = fields.Int(
            load_default=lambda: "2",
            validate_default=True,
            allow_none=allow_none,
        )

    if allow_none:
        assert ItemSchema().load({"quantity": None}) == expected
    else:
        with pytest.raises(ValidationError) as excinfo:
            ItemSchema().load({"quantity": None})
        assert excinfo.value.messages == expected


def test_many_validated_defaults_track_source_and_errors():
    calls = 0
    sources = []

    def get_default():
        nonlocal calls
        calls += 1
        return "0"

    class TrackingInt(fields.Int):
        def _deserialize(self, value, attr, data, **kwargs):
            sources.append(kwargs["is_default"])
            assert kwargs["default"] is kwargs["is_default"]
            return super()._deserialize(value, attr, data, **kwargs)

    class ItemSchema(Schema):
        quantity = TrackingInt(
            load_default=get_default,
            validate_default=True,
            validate=validate.Range(min=1),
        )

    with pytest.raises(ValidationError) as excinfo:
        ItemSchema(many=True).load([{}, {"quantity": "2"}])

    assert excinfo.value.messages == {
        0: {"quantity": ["Must be greater than or equal to 1."]}
    }
    assert excinfo.value.valid_data == [{}, {"quantity": 2}]
    assert calls == 1
    assert sources == [True, False]


def test_nested_validated_default_supports_many_and_tracks_source():
    calls = 0
    sources = []

    def get_default():
        nonlocal calls
        calls += 1
        return "2"

    class TrackingInt(fields.Int):
        def _deserialize(self, value, attr, data, **kwargs):
            sources.append(kwargs["is_default"])
            return super()._deserialize(value, attr, data, **kwargs)

    class ItemSchema(Schema):
        quantity = TrackingInt(load_default=get_default, validate_default=True)

    item_schema = ItemSchema()
    class ItemsSchema(Schema):
        items = fields.Nested(item_schema, many=True)

    assert item_schema.load([{}, {"quantity": "3"}], many=True) == [
        {"quantity": 2},
        {"quantity": 3},
    ]
    result = ItemsSchema().load({"items": [{}, {"quantity": "3"}]})

    assert result == {"items": [{"quantity": 2}, {"quantity": 3}]}
    assert calls == 2
    assert sources == [True, False, True, False]


def test_nested_validated_default_reports_errors_with_sources():
    calls = 0
    sources = []

    def get_default():
        nonlocal calls
        calls += 1
        return "0"

    class TrackingInt(fields.Int):
        def _deserialize(self, value, attr, data, **kwargs):
            sources.append(kwargs["is_default"])
            return super()._deserialize(value, attr, data, **kwargs)

    class ItemSchema(Schema):
        quantity = TrackingInt(
            load_default=get_default,
            validate_default=True,
            validate=validate.Range(min=1),
        )

    class ItemsSchema(Schema):
        items = fields.Nested(ItemSchema, many=True)

    with pytest.raises(ValidationError) as excinfo:
        ItemsSchema().load({"items": [{}, {"quantity": "2"}]})

    assert excinfo.value.messages == {
        "items": {0: {"quantity": ["Must be greater than or equal to 1."]}}
    }
    assert calls == 1
    assert sources == [True, False]


def test_custom_deserialization_and_schema_validator_see_same_converted_value():
    converted = []
    validated = []

    class ShiftedInt(fields.Int):
        def _deserialize(self, value, attr, data, **kwargs):
            result = super()._deserialize(value, attr, data, **kwargs) + 1
            converted.append(result)
            return result

    class ItemSchema(Schema):
        quantity = ShiftedInt(load_default=lambda: "1", validate_default=True)

        @validates_schema
        def record_quantity(self, data, **kwargs):
            validated.append(data["quantity"])

    assert ItemSchema().load({}) == {"quantity": 2}
    assert converted == [2]
    assert validated == [2]


def test_validated_default_does_not_modify_declared_fields():
    def get_default():
        return "2"

    class ItemSchema(Schema):
        quantity = fields.Int(load_default=get_default, validate_default=True)

    assert ItemSchema().load({}) == {"quantity": 2}
    assert ItemSchema._declared_fields["quantity"].load_default is get_default
    assert ItemSchema().load({}) == {"quantity": 2}
    assert ItemSchema._declared_fields["quantity"].load_default is get_default


def test_validate_load_default_alias():
    class ItemSchema(Schema):
        quantity = fields.Int(load_default=lambda: "2", validate_load_default=True)

    assert ItemSchema().load({}) == {"quantity": 2}
