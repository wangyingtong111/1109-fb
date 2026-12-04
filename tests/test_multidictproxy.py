from __future__ import annotations

import pytest
from marshmallow import Schema
from werkzeug.datastructures import MultiDict

from webargs import fields
from webargs.core import Parser
from webargs.multidictproxy import MultiDictProxy


class ChecklistSchema(Schema):
    material = fields.List(fields.Str())
    limit = fields.List(fields.Int())


def test_legacy_multi_value_order_is_unchanged():
    class PageSchema(Schema):
        page = fields.List(fields.Int())

    proxy = MultiDictProxy(
        MultiDict([("page", "3"), ("page", "1"), ("page", "7")]), PageSchema()
    )
    assert proxy["page"] == ["3", "1", "7"]
    assert proxy.load_grouped().groups == []


def test_grouped_values_are_paired_within_their_own_groups():
    proxy = MultiDictProxy(
        MultiDict(
            [
                ("groups[2][material]", "A"),
                ("groups[8][material]", "B"),
                ("groups[8][limit]", "7"),
            ]
        ),
        ChecklistSchema(),
    )

    result = proxy.load_grouped()
    assert result == {"groups": [["B", 7]], "missing": ["2.limit"]}
    assert result.group_ids == ["8"]
    assert result.partial_groups[0].id == "2"
    assert result.partial_groups[0]["material"] == "A"


def test_grouped_valid_groups_keep_submitted_order():
    proxy = MultiDictProxy(
        MultiDict(
            [
                ("groups[8][material]", "B"),
                ("groups[8][limit]", "7"),
                ("groups[2][material]", "A"),
                ("groups[2][limit]", "3"),
            ]
        ),
        ChecklistSchema(),
    )

    result = proxy.load_grouped()
    assert result.as_pairs() == [["B", 7], ["A", 3]]
    assert result.group_ids == ["8", "2"]


def test_grouped_fields_follow_first_appearance_order():
    proxy = MultiDictProxy(
        MultiDict(
            [
                ("groups[8][limit]", "7"),
                ("groups[8][material]", "B"),
            ]
        ),
        ChecklistSchema(),
    )

    result = proxy.load_grouped()
    assert result.as_pairs() == [[7, "B"]]
    assert list(result.groups[0]) == ["limit", "material"]


def test_grouped_field_order_is_local_to_each_group():
    proxy = MultiDictProxy(
        MultiDict(
            [
                ("groups[2][material]", "A"),
                ("groups[2][limit]", "3"),
                ("groups[8][limit]", "7"),
                ("groups[8][material]", "B"),
            ]
        ),
        ChecklistSchema(),
    )

    result = proxy.load_grouped()
    assert result.as_pairs() == [["A", 3], [7, "B"]]
    assert [list(group) for group in result.groups] == [
        ["material", "limit"],
        ["limit", "material"],
    ]


def test_explicit_group_fields_and_per_group_extras():
    class ExplicitSchema(Schema):
        material = fields.List(fields.Str(), metadata={"grouped": True})
        limit = fields.List(fields.Int(), metadata={"grouped": True})
        note = fields.Str()

    proxy = MultiDictProxy(
        MultiDict(
            [
                ("groups[2][material]", "A"),
                ("groups[2][limit]", "3"),
                ("groups[2][note]", "keep"),
                ("groups[8][material]", "B"),
                ("groups[8][limit]", "7"),
                ("groups[8][note]", "ignored"),
            ]
        ),
        ExplicitSchema(),
        allow_extra={2: {"note"}},
    )

    result = proxy.load_grouped()
    assert result == [["A", 3]]
    assert result.extras["2"] == {"note": "keep"}
    assert result.invalid == [
        {
            "group": "8",
            "field": "note",
            "value": "ignored",
            "reason": "unexpected_field",
        }
    ]
    assert result.group_ids == ["2"]
    assert result.partial_groups[0].id == "8"
    assert result.partial_groups[0].as_list() == ["B", 7]


def test_unexpected_group_field_does_not_hide_another_valid_group():
    proxy = MultiDictProxy(
        MultiDict(
            [
                ("groups[2][material]", "A"),
                ("groups[2][limit]", "3"),
                ("groups[2][colour]", "red"),
                ("groups[8][material]", "B"),
                ("groups[8][limit]", "7"),
            ]
        ),
        ChecklistSchema(),
    )

    result = proxy.load_grouped()
    assert result.group_ids == ["8"]
    assert result.as_pairs() == [["B", 7]]
    assert result.invalid == [
        {
            "group": "2",
            "field": "colour",
            "value": "red",
            "reason": "unknown_field",
        }
    ]


def test_duplicate_value_in_one_group_requires_an_explicit_choice():
    proxy = MultiDictProxy(
        MultiDict(
            [
                ("groups[2][material]", "A"),
                ("groups[2][limit]", "3"),
                ("groups[8][material]", "B"),
                ("groups[8][material]", "C"),
                ("groups[8][limit]", "7"),
            ]
        ),
        ChecklistSchema(),
    )

    result = proxy.load_grouped()
    assert result.group_ids == ["2"]
    assert result.conflicts == [
        {
            "group": "8",
            "field": "material",
            "values": ["B", "C"],
            "reason": "ambiguous",
        }
    ]
    assert result.partial_groups[0].id == "8"
    assert result.partial_groups[0]["limit"] == 7


def test_group_can_opt_into_repeated_values():
    proxy = MultiDictProxy(
        MultiDict(
            [
                ("groups[8][material]", "B"),
                ("groups[8][material]", "C"),
                ("groups[8][limit]", "7"),
            ]
        ),
        ChecklistSchema(),
        allow_multiple={"8": {"material"}},
    )

    result = proxy.load_grouped()
    assert result.groups[0]["material"] == ["B", "C"]
    assert result.groups[0]["limit"] == 7


def test_bad_group_number_reports_raw_value_and_field():
    class PageSchema(Schema):
        material = fields.Str()
        limit = fields.Int()

    proxy = MultiDictProxy(
        MultiDict(
            [
                ("material[two]", "A"),
                ("limit[two]", "3"),
                ("material[8]", "B"),
                ("limit[8]", "7"),
            ]
        ),
        PageSchema(),
        group_type=int,
    )

    result = proxy.load_grouped()
    assert result == [["B", 7]]
    assert result.invalid[0] == {
        "group": "two",
        "field": "material",
        "value": "A",
        "reason": "invalid_group",
    }
    assert result.invalid[1] == {
        "group": "two",
        "field": "limit",
        "value": "3",
        "reason": "invalid_group",
    }


@pytest.mark.parametrize(
    "data",
    [
        [
            ("groups[2][material]", "A"),
            ("groups[8][material]", "B"),
            ("groups[8][limit]", "7"),
        ],
        [
            ("material[2]", "A"),
            ("material[8]", "B"),
            ("limit[8]", "7"),
        ],
        [
            ("checklists[2][material]", "A"),
            ("checklists[8][material]", "B"),
            ("checklists[8][limit]", "7"),
        ],
        [
            ("groups.2.material", "A"),
            ("groups.8.material", "B"),
            ("groups.8.limit", "7"),
        ],
    ],
)
def test_supported_group_key_spellings(data):
    result = MultiDictProxy(MultiDict(data), ChecklistSchema()).load_grouped()
    assert result == {"groups": [["B", 7]], "missing": ["2.limit"]}


def test_as_lists_can_be_requested_explicitly():
    proxy = MultiDictProxy(
        MultiDict(
            [
                ("groups[8][material]", "B"),
                ("groups[8][limit]", "7"),
            ]
        ),
        ChecklistSchema(),
    )

    result = proxy.load_grouped(as_lists=True)
    assert result.as_pairs() == [[["B"], [7]]]


def test_group_fields_can_use_data_keys():
    class DataKeySchema(Schema):
        material = fields.List(fields.Str(), data_key="Material")
        limit = fields.List(fields.Int(), data_key="Limit")

    result = MultiDictProxy(
        MultiDict(
            [
                ("groups[2][Material]", "A"),
                ("groups[8][Material]", "B"),
                ("groups[8][Limit]", "7"),
            ]
        ),
        DataKeySchema(),
    ).load_grouped()

    assert result == {"groups": [{"Material": "B", "Limit": 7}], "missing": ["2.Limit"]}


def test_parser_group_configuration_is_passed_to_the_proxy():
    class GroupedParser(Parser):
        GROUP_KEY = "items"
        GROUPED_FIELDS = ("material", "limit")

    proxy = GroupedParser()._makeproxy(
        MultiDict(
            [
                ("items[2][material]", "A"),
                ("items[8][material]", "B"),
                ("items[8][limit]", "7"),
            ]
        ),
        ChecklistSchema(),
    )

    assert proxy.load_grouped() == {"groups": [["B", 7]], "missing": ["2.limit"]}
