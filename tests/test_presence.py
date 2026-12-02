import json

import pytest

from tests.common import DummyPostData
from wtforms import BooleanField
from wtforms import FieldList
from wtforms import Form
from wtforms import FormField
from wtforms import StringField
from wtforms.presence import PresenceReport
from wtforms.presence import merge_presence


class DelegateBlock(Form):
    delegate = BooleanField()


class Sheet(Form):
    block = FormField(DelegateBlock)
    note = StringField()


def _probe_run(mark):
    """Mirror of the critical-wtforms-07 probe, driven by presence metadata."""
    data = {"note": "new"}
    if mark:
        data["block-touched"] = "1"
    form = Sheet(DummyPostData(data), data={"block": {"delegate": True}})
    active = form.block.delegate
    record = form.presence.by_name("block-delegate")
    present = record.present
    return [active.data if present else True, present]


def test_critical_probe_main_and_edge():
    assert _probe_run(False) == [True, False]
    assert [_probe_run(False), _probe_run(True)] == [[True, False], [False, True]]


def test_raw_data_truthiness_is_not_enough():
    # The naive "bool(raw_data)" shortcut cannot see the touched group's
    # explicit unchecked state: raw_data is an empty list in both rounds.
    quiet = Sheet(DummyPostData({"note": "new"}), data={"block": {"delegate": True}})
    touched = Sheet(
        DummyPostData({"note": "new", "block-touched": "1"}),
        data={"block": {"delegate": True}},
    )
    assert quiet.block.delegate.raw_data == []
    assert touched.block.delegate.raw_data == []
    assert bool(quiet.block.delegate.raw_data) is False
    assert bool(touched.block.delegate.raw_data) is False
    assert quiet.block.delegate.present is False
    assert touched.block.delegate.present is True
    assert touched.block.delegate.group_touched is True


def test_two_request_merge_manifest_sequence():
    state = {"note": "原有说明", "block": {"delegate": True}}

    first = Sheet(DummyPostData({"note": "新的说明"}), data=state)
    report_first = first.presence
    merged_first, changes_first = first.merge_into(state)

    assert merged_first["block"]["delegate"] is True
    assert merged_first["note"] == "新的说明"
    assert changes_first.paths == [("note",)]
    assert changes_first.names == ["note"]
    delegate_record = report_first.by_name("block-delegate")
    assert delegate_record.present is False
    assert delegate_record.key_present is False

    second = Sheet(DummyPostData({"block-touched": "1"}), data=merged_first)
    merged_second, changes_second = second.merge_into(merged_first)

    assert merged_second["note"] == "新的说明"
    assert merged_second["block"]["delegate"] is False
    assert changes_second.paths == [("block", "delegate")]
    assert changes_second.names == ["block-delegate"]
    change = changes_second.changes[0]
    assert change.reason == "explicit_clear"
    assert change.old is True
    assert change.new is False
    record = second.presence.by_name("block-delegate")
    assert record.present is True
    assert record.key_present is False
    assert record.group_touched is True
    assert record.explicit_unchecked is True


def test_explicit_empty_description_is_present_and_applied():
    state = {"note": "一段不能丢的说明", "block": {"delegate": True}}
    form = Sheet(DummyPostData({"note": ""}), data=state)
    record = form.presence.by_name("note")

    assert record.key_present is True
    assert record.present is True
    assert record.raw_data == ("",)
    assert form.note.data == ""

    merged, changes = form.merge_into(state)
    assert merged["note"] == ""
    assert merged["block"]["delegate"] is True
    assert changes.paths == [("note",)]
    assert changes.changes[0].reason == "explicit_empty"


def test_filtered_empty_value_keeps_real_source():
    def strip_whitespace(value):
        return value.strip() if isinstance(value, str) else value

    class FilteredSheet(Form):
        note = StringField(filters=[strip_whitespace])
        block = FormField(DelegateBlock)

    form = FilteredSheet(
        DummyPostData({"note": "   ", "block-touched": "1"}),
        data={"note": "old", "block": {"delegate": True}},
    )
    note_record = form.presence.by_name("note")
    delegate_record = form.presence.by_name("block-delegate")

    # Conversion/filter order is unchanged: processed data is empty...
    assert form.note.data == ""
    assert note_record.data == ""
    # ...but the actual request source and existence are still recorded.
    assert note_record.raw_data == ("   ",)
    assert note_record.key_present is True
    assert note_record.present is True
    assert delegate_record.explicit_unchecked is True

    merged, changes = form.merge_into(
        {"note": "old", "block": {"delegate": True}}
    )
    assert merged["note"] == ""
    assert merged["block"]["delegate"] is False
    assert {change.name for change in changes} == {"note", "block-delegate"}


def test_legacy_full_submission_keeps_old_false_behavior():
    class PlainDelegateForm(Form):
        delegate = BooleanField()

    # A normal complete POST with the checkbox omitted still converts to
    # False exactly as before; presence metadata is additive.
    form = PlainDelegateForm(DummyPostData({}))
    assert form.delegate.data is False
    assert form.delegate.raw_data == []
    assert form.delegate.present is False

    checked_false = PlainDelegateForm(DummyPostData({"delegate": ["false"]}))
    assert checked_false.delegate.data is False
    assert checked_false.delegate.key_present is True
    assert checked_false.delegate.present is True

    # The partial-edit shape keeps the old processed value on the field
    # itself while the presence-aware merge preserves the stored source.
    partial = Sheet(DummyPostData({"note": "x"}), data={"block": {"delegate": True}})
    assert partial.block.delegate.data is False
    merged, changes = partial.merge_into(
        {"note": "旧说明", "block": {"delegate": True}}
    )
    assert merged["block"]["delegate"] is True
    assert merged["note"] == "x"
    assert changes.paths == [("note",)]


class DelegateArea(Form):
    allow = BooleanField()


class MaterialRow(Form):
    title = StringField()
    delegate = FormField(DelegateArea)


class QuotaApplication(Form):
    description = StringField()
    materials = FieldList(FormField(MaterialRow))


def test_reorderable_rows_bind_presence_to_each_business_row():
    source = {
        "description": "小时额度申请",
        "materials": [
            {"title": "资料行一", "delegate": {"allow": True}},
            {"title": "资料行二", "delegate": {"allow": True}},
        ],
    }
    post = DummyPostData(
        {
            "materials-0-title": ["资料行一已修改"],
            "materials-1-delegate-touched": ["1"],
            # Same short field names from unrelated/top-level areas must
            # never trigger the row-scoped delegate areas.
            "delegate": ["1"],
            "allow": ["1"],
        }
    )
    form = QuotaApplication(post, data=source)
    report = form.presence

    row0_delegate = report.get(("materials", 0, "delegate", "allow"))
    row1_delegate = report.get(("materials", 1, "delegate", "allow"))
    row0_title = report.get(("materials", 0, "title"))

    assert row0_title.present is True
    assert row0_title.name == "materials-0-title"
    assert row0_delegate.present is False
    assert row0_delegate.group_touched is False
    assert row0_delegate.data is False  # legacy conversion still happens

    assert row1_delegate.present is True
    assert row1_delegate.key_present is False
    assert row1_delegate.group_touched is True
    assert row1_delegate.explicit_unchecked is True
    assert row1_delegate.name == "materials-1-delegate-allow"
    assert row1_delegate.raw_data == ()

    # Short-name collisions are not bound to any declared nested path.
    assert report.by_name("allow") is None
    assert report.by_name("delegate") is None

    merged, changes = form.merge_into(source)

    assert merged["materials"][0]["title"] == "资料行一已修改"
    assert merged["materials"][0]["delegate"]["allow"] is True
    assert merged["materials"][1]["title"] == "资料行二"
    assert merged["materials"][1]["delegate"]["allow"] is False

    assert changes.paths == [
        ("materials", 0, "title"),
        ("materials", 1, "delegate", "allow"),
    ]
    assert changes.names == [
        "materials-0-title",
        "materials-1-delegate-allow",
    ]
    assert [change.reason for change in changes] == ["submitted", "explicit_clear"]


def test_presence_snapshot_supports_preview_recheck_and_redo():
    state = {"note": "原有说明", "block": {"delegate": True}}

    first = Sheet(DummyPostData({"note": "新的说明"}), data=state)
    snapshot = first.presence.to_dict()
    assert json.dumps(snapshot, ensure_ascii=False)

    # The failed pre-review can re-read exactly how round one was
    # interpreted: the delegate path processed to False but was absent.
    delegate_snapshot = next(
        record for record in snapshot["records"] if record["name"] == "block-delegate"
    )
    assert delegate_snapshot["data"] is False
    assert delegate_snapshot["present"] is False

    # Redo replays the frozen interpretation; the non-participating group
    # must not become a clear intent on replay.
    replayed = PresenceReport.from_dict(json.loads(json.dumps(snapshot)))
    redone, redone_changes = merge_presence(
        {"note": "原有说明", "block": {"delegate": True}}, replayed
    )
    assert redone["block"]["delegate"] is True
    assert redone_changes.paths == [("note",)]

    # The second round is a separate, explicit interpretation.
    second = Sheet(DummyPostData({"block-touched": "1"}), data=redone)
    second_snapshot = second.presence.to_dict()
    second_report = PresenceReport.from_dict(second_snapshot)
    final, final_changes = merge_presence(redone, second_report)
    assert final["block"]["delegate"] is False
    assert final_changes.paths == [("block", "delegate")]


def test_form_without_formdata_has_no_present_paths():
    form = Sheet(data={"note": "stored", "block": {"delegate": True}})
    report = form.presence
    assert report.present_paths == []
    merged, changes = form.merge_into({"note": "stored", "block": {"delegate": True}})
    assert merged == {"note": "stored", "block": {"delegate": True}}
    assert len(changes) == 0


def test_unknown_marker_does_not_trigger_declared_groups():
    form = Sheet(
        DummyPostData({"ghost-touched": "1", "note": "x"}),
        data={"block": {"delegate": True}},
    )
    assert form.block.delegate.present is False
    record = form.presence.by_name("block-delegate")
    assert record.present is False
    merged, changes = form.merge_into({"note": "旧说明", "block": {"delegate": True}})
    assert merged["block"]["delegate"] is True
    assert merged["note"] == "x"
    assert changes.paths == [("note",)]


def test_report_lookup_and_serialization_roundtrip():
    form = QuotaApplication(
        DummyPostData(
            {
                "materials-0-title": ["t"],
                "materials-0-delegate-touched": ["1"],
            }
        ),
        data={"materials": [{"title": "old", "delegate": {"allow": True}}]},
    )
    report = form.presence
    assert report.get(("materials", 0, "title")).name == "materials-0-title"
    assert report.by_name("materials-0-delegate-allow").explicit_unchecked is True
    restored = PresenceReport.from_dict(report.to_dict())
    assert [record.name for record in restored.records] == [
        record.name for record in report.records
    ]


@pytest.mark.parametrize(
    "post,expected_present",
    [
        ({"block-delegate": ["y"]}, True),
        ({"block-delegate": ["false"]}, True),
        ({"block-touched": [""]}, True),
        ({}, False),
    ],
)
def test_direct_and_marker_presence_matrix(post, expected_present):
    form = Sheet(DummyPostData(post), data={"block": {"delegate": True}})
    assert form.block.delegate.present is expected_present
