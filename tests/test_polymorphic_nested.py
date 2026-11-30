import pytest

from marshmallow import (
    EXCLUDE,
    INCLUDE,
    RAISE,
    Schema,
    ValidationError,
    fields,
    validates_schema,
)

attachment_validations = []


class LinkSchema(Schema):
    title = fields.Str()
    url = fields.Url(required=True)


class AttachmentSchema(Schema):
    title = fields.Str()
    file = fields.Str(required=True)
    size = fields.Int(load_default=1)

    @validates_schema
    def _track_validation(self, data, **kwargs):
        attachment_validations.append(data)


class RequestSchema(Schema):
    item = fields.Nested({"link": LinkSchema, "attachment": AttachmentSchema})


class BatchSchema(Schema):
    items = fields.Nested(
        {"link": LinkSchema, "attachment": AttachmentSchema},
        many=True,
    )


def test_valid_link_and_attachment_round_trip_with_type():
    request_schema = RequestSchema()

    link = request_schema.load(
        {
            "item": {
                "kind": "link",
                "title": "Guide",
                "url": "https://example.com/guide",
            }
        }
    )
    attachment = request_schema.load(
        {
            "item": {
                "kind": "attachment",
                "title": "Bundle",
                "file": "bundle.zip",
                "size": "42",
            }
        }
    )

    assert link["item"]["kind"] == "link"
    assert attachment["item"]["kind"] == "attachment"
    assert attachment["item"]["size"] == 42
    assert request_schema.load(request_schema.dump(link)) == link
    assert request_schema.load(request_schema.dump(attachment)) == attachment


def test_selected_branch_reports_its_own_error_and_does_not_run_other_branch():
    attachment_validations.clear()

    with pytest.raises(ValidationError) as excinfo:
        RequestSchema().load(
            {
                "item": {
                    "kind": "link",
                    "title": "Guide",
                    "file": "bundle.zip",
                }
            }
        )

    assert excinfo.value.messages == {
        "item": {
            "url": ["Missing data for required field."],
            "file": ["Unknown field."],
        }
    }
    assert excinfo.value.valid_data["item"]["kind"] == "link"
    assert "file" not in excinfo.value.valid_data["item"]
    assert "size" not in excinfo.value.valid_data["item"]
    assert attachment_validations == []


def test_missing_and_unknown_kind_report_at_discriminator():
    with pytest.raises(ValidationError) as excinfo:
        RequestSchema().load({"item": {"title": "No kind"}})
    assert excinfo.value.messages == {
        "item": {"kind": ["Missing data for required field."]}
    }

    with pytest.raises(ValidationError) as excinfo:
        RequestSchema().load({"item": {"kind": "other", "title": "Unknown"}})
    assert excinfo.value.messages["item"]["kind"][0].startswith("Unknown kind 'other'.")


def test_many_reports_each_bad_row_and_keeps_valid_rows():
    attachments = [
        {
            "kind": "link",
            "title": "Guide",
            "url": "https://example.com/guide",
        },
        {
            "kind": "attachment",
            "title": "Bundle",
            "file": "bundle.zip",
        },
        {"kind": "other", "title": "Unknown"},
        {"title": "No kind"},
    ]

    with pytest.raises(ValidationError) as excinfo:
        BatchSchema().load({"items": attachments})

    errors = excinfo.value.messages["items"]
    assert set(errors) == {2, 3}
    assert errors[2]["kind"][0].startswith("Unknown kind 'other'.")
    assert errors[3]["kind"] == ["Missing data for required field."]

    valid_data = excinfo.value.valid_data["items"]
    assert valid_data[0] == {
        "title": "Guide",
        "url": "https://example.com/guide",
        "kind": "link",
    }
    assert valid_data[1] == {
        "title": "Bundle",
        "file": "bundle.zip",
        "size": 1,
        "kind": "attachment",
    }


def test_many_schema_records_keep_indexed_errors_and_valid_rows():
    records = [
        {
            "item": {
                "kind": "link",
                "title": "Guide",
                "url": "https://example.com/guide",
            }
        },
        {"item": {"kind": "other", "title": "Unknown"}},
        {"item": {"title": "No kind"}},
    ]

    with pytest.raises(ValidationError) as excinfo:
        RequestSchema().load(records, many=True)

    assert set(excinfo.value.messages) == {1, 2}
    assert excinfo.value.messages[1]["item"]["kind"][0].startswith(
        "Unknown kind 'other'."
    )
    assert excinfo.value.messages[2]["item"]["kind"] == [
        "Missing data for required field."
    ]
    assert excinfo.value.valid_data[0]["item"] == records[0]["item"] | {"kind": "link"}


def test_partial_update_can_use_explicit_kind_context():
    loaded = RequestSchema().load(
        {"item": {"title": "Updated"}},
        partial=True,
        kind="attachment",
    )
    assert loaded == {
        "item": {
            "title": "Updated",
            "kind": "attachment",
        }
    }

    loaded = RequestSchema().load(
        {"item": {"title": "Updated"}},
        partial=True,
        context={"item": {"type": "attachment"}},
    )
    assert loaded["item"]["kind"] == "attachment"

    class FixedKindRequestSchema(Schema):
        item = fields.Nested(
            {"link": LinkSchema, "attachment": AttachmentSchema},
            kind="attachment",
        )

    loaded = FixedKindRequestSchema().load({"item": {"title": "Updated"}}, partial=True)
    assert loaded["item"]["kind"] == "attachment"


def test_conflicting_kind_fails_without_mixing_branches():
    attachment_validations.clear()

    with pytest.raises(ValidationError) as excinfo:
        RequestSchema().load(
            {
                "item": {
                    "kind": "link",
                    "title": "Updated",
                    "url": "https://example.com/guide",
                }
            },
            partial=True,
            kind="attachment",
        )

    assert excinfo.value.messages == {
        "item": {"kind": ["Kind 'link' conflicts with expected kind 'attachment'."]}
    }
    assert attachment_validations == []

    with pytest.raises(ValidationError) as excinfo:
        RequestSchema().load(
            {
                "item": {
                    "title": "Updated",
                    "url": "https://example.com/guide",
                }
            },
            partial=True,
            kind="attachment",
        )
    assert excinfo.value.messages == {"item": {"url": ["Unknown field."]}}
    assert excinfo.value.valid_data["item"]["kind"] == "attachment"


def test_round_trip_uses_branch_aliases_and_unknown_setting():
    class AliasedLinkSchema(Schema):
        title = fields.Str()
        url = fields.Url(required=True, data_key="href")

    class AliasedAttachmentSchema(Schema):
        title = fields.Str()
        file = fields.Str(required=True, data_key="fileName")
        size = fields.Int(data_key="byteSize")

    class AliasedRequestSchema(Schema):
        item = fields.Nested(
            {
                "link": AliasedLinkSchema,
                "attachment": AliasedAttachmentSchema,
            },
            discriminator="kind",
            unknown=EXCLUDE,
        )

    request_schema = AliasedRequestSchema()
    link = request_schema.load(
        {
            "item": {
                "kind": "link",
                "title": "Guide",
                "href": "https://example.com/guide",
                "fileName": "ignored.zip",
            }
        }
    )
    attachment = request_schema.load(
        {
            "item": {
                "kind": "attachment",
                "title": "Bundle",
                "fileName": "bundle.zip",
                "byteSize": "42",
            }
        }
    )

    assert link == {
        "item": {
            "title": "Guide",
            "url": "https://example.com/guide",
            "kind": "link",
        }
    }
    assert attachment == {
        "item": {
            "title": "Bundle",
            "file": "bundle.zip",
            "size": 42,
            "kind": "attachment",
        }
    }
    assert request_schema.dump(link) == {
        "item": {
            "title": "Guide",
            "href": "https://example.com/guide",
            "kind": "link",
        }
    }
    assert request_schema.dump(attachment) == {
        "item": {
            "title": "Bundle",
            "fileName": "bundle.zip",
            "byteSize": 42,
            "kind": "attachment",
        }
    }
    assert request_schema.load(request_schema.dump(link)) == link
    assert request_schema.load(request_schema.dump(attachment)) == attachment


def test_branch_specific_unknown_setting_is_used():
    class ExcludingLinkSchema(LinkSchema):
        class Meta:
            unknown = EXCLUDE

    class IncludingAttachmentSchema(AttachmentSchema):
        class Meta:
            unknown = INCLUDE

    class BranchSettingsRequestSchema(Schema):
        item = fields.Nested(
            {
                "link": ExcludingLinkSchema,
                "attachment": IncludingAttachmentSchema,
            }
        )

    request_schema = BranchSettingsRequestSchema()
    link = request_schema.load(
        {
            "item": {
                "kind": "link",
                "title": "Guide",
                "url": "https://example.com/guide",
                "extra": "dropped",
            }
        }
    )
    attachment = request_schema.load(
        {
            "item": {
                "kind": "attachment",
                "title": "Bundle",
                "file": "bundle.zip",
                "extra": "kept",
            }
        }
    )

    assert "extra" not in link["item"]
    assert attachment["item"]["extra"] == "kept"


def test_strict_unknown_setting_applies_to_selected_branch_only():
    class StrictRequestSchema(Schema):
        item = fields.Nested(
            {"link": LinkSchema, "attachment": AttachmentSchema},
            unknown=RAISE,
        )

    with pytest.raises(ValidationError) as excinfo:
        StrictRequestSchema().load(
            {
                "item": {
                    "kind": "attachment",
                    "title": "Bundle",
                    "file": "bundle.zip",
                    "url": "https://example.com/guide",
                }
            }
        )
    assert excinfo.value.messages == {"item": {"url": ["Unknown field."]}}


def test_child_can_declare_dump_only_discriminator():
    class DumpOnlyKindLinkSchema(LinkSchema):
        kind = fields.Str(dump_only=True)

    class DumpOnlyKindRequestSchema(Schema):
        item = fields.Nested(
            {
                "link": DumpOnlyKindLinkSchema,
                "attachment": AttachmentSchema,
            }
        )

    request_schema = DumpOnlyKindRequestSchema()
    loaded = request_schema.load(
        {
            "item": {
                "kind": "link",
                "title": "Guide",
                "url": "https://example.com/guide",
            }
        }
    )
    assert loaded["item"]["kind"] == "link"
    assert request_schema.dump(loaded)["item"]["kind"] == "link"


def test_fixed_nested_is_unchanged_and_aliases_are_available():
    class FixedRequestSchema(Schema):
        item = fields.Nested(LinkSchema)

    request_schema = FixedRequestSchema()
    loaded = request_schema.load(
        {
            "item": {
                "title": "Guide",
                "url": "https://example.com/guide",
            }
        }
    )
    assert loaded == {"item": {"title": "Guide", "url": "https://example.com/guide"}}
    assert request_schema.dump(loaded) == loaded

    polymorphic = fields.PolymorphicNested(
        {"link": LinkSchema, "attachment": AttachmentSchema}
    )
    assert set(polymorphic.schemas) == {"link", "attachment"}

    one_of = fields.OneOf(schemas={"link": LinkSchema, "attachment": AttachmentSchema})
    assert set(one_of.kind_schemas) == {"link", "attachment"}
