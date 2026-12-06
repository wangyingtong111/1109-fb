"""Tests for type-aware list deduplication during config merges."""

from __future__ import annotations

from typing import Any

import pytest

from omegaconf import ListConfig, ListMergeMode, OmegaConf


def typed_projection(config: ListConfig) -> list[list[Any]]:
    return [[type(item).__name__, item] for item in config]


def test_merge_dedupe_by_type_critical_scenario() -> None:
    base = OmegaConf.create(
        {
            "rule_value": 0,
            "choices": [False, "x", "${rule_value}"],
        }
    )
    overlay = OmegaConf.create({"choices": [0, False, "x", 5]})

    merged = OmegaConf.merge(base, overlay, dedup=True)

    assert isinstance(merged, type(base))
    assert isinstance(merged["choices"], ListConfig)
    assert typed_projection(merged["choices"]) == [
        ["bool", False],
        ["str", "x"],
        ["int", 0],
        ["int", 5],
    ]


def test_merge_dedupe_keeps_base_reference_node_and_scope() -> None:
    base = OmegaConf.create({"rule_value": 0, "choices": [False, "x", "${rule_value}"]})
    overlay = OmegaConf.create({"choices": [0, False, "x", 5]})

    merged = OmegaConf.merge(base, overlay, list_merge="dedupe_by_type")
    kept_reference = merged["choices"]._content[2]

    # The first occurrence of the int 0 is the base interpolation node, so the
    # reference expression is retained instead of being flattened to a value.
    assert kept_reference._is_interpolation()
    assert kept_reference._value() == "${rule_value}"
    assert merged["choices"][2] == 0

    rendered = OmegaConf.to_yaml(merged)
    assert "- ${rule_value}" in rendered

    roundtrip = OmegaConf.create(rendered)
    assert typed_projection(roundtrip["choices"]) == [
        ["bool", False],
        ["str", "x"],
        ["int", 0],
        ["int", 5],
    ]
    assert OmegaConf.to_container(merged, resolve=True) == {
        "rule_value": 0,
        "choices": [False, "x", 0, 5],
    }


def test_merge_dedupe_main_short_list() -> None:
    base = OmegaConf.create(["x"])
    overlay = OmegaConf.create(["y", "z"])

    merged = OmegaConf.merge_deduplicated(base, overlay)

    assert list(merged) == ["x", "y", "z"]


def test_merge_dedupe_accepts_explicit_mode_enum() -> None:
    merged = OmegaConf.merge(
        OmegaConf.create(["x", False]),
        OmegaConf.create(["x", 0]),
        list_merge=ListMergeMode.DEDUPE_BY_TYPE,
    )

    assert typed_projection(merged) == [["str", "x"], ["bool", False], ["int", 0]]


def test_default_merge_still_replaces_lists() -> None:
    base = OmegaConf.create({"rule_value": 0, "choices": [False, "x", "${rule_value}"]})
    overlay = OmegaConf.create({"choices": [0, False, "x", 5]})

    merged = OmegaConf.merge(base, overlay)

    # Historical override semantics: the overlay list replaces the base list.
    assert typed_projection(merged["choices"]) == [
        ["int", 0],
        ["bool", False],
        ["str", "x"],
        ["int", 5],
    ]

    short_base = OmegaConf.create(["x"])
    short_overlay = OmegaConf.create(["y", "z"])
    assert list(OmegaConf.merge(short_base, short_overlay)) == ["y", "z"]


def test_dedup_distinguishes_bool_false_from_int_zero() -> None:
    merged = OmegaConf.merge(
        OmegaConf.create([False, 0]),
        OmegaConf.create([0, False]),
        list_merge="dedup_by_type",
    )

    assert typed_projection(merged) == [["bool", False], ["int", 0]]

    merged = OmegaConf.merge(
        OmegaConf.create([False]),
        OmegaConf.create([0]),
        dedupe=True,
    )
    assert typed_projection(merged) == [["bool", False], ["int", 0]]


@pytest.mark.parametrize(
    ("base_items", "overlay_items", "expected"),
    [
        ([1, 1], [1], [1]),
        (["x", "x"], ["x"], ["x"]),
        ([False, False], [False], [False]),
        ([1, "a", True], [True, 1, "b", 2], [1, "a", True, "b", 2]),
        ([1, 2], [2, 3], [1, 2, 3]),
    ],
)
def test_dedup_first_occurrence_order(
    base_items: list[Any], overlay_items: list[Any], expected: list[Any]
) -> None:
    merged = OmegaConf.merge(
        OmegaConf.create(base_items),
        OmegaConf.create(overlay_items),
        list_merge="dedupe",
    )
    assert list(merged) == expected


def test_dedup_does_not_stringify_values() -> None:
    merged = OmegaConf.merge(
        OmegaConf.create([1, "1"]),
        OmegaConf.create(["1", 1]),
        dedup=True,
    )
    assert typed_projection(merged) == [["int", 1], ["str", "1"]]


def test_input_trees_remain_readable_after_dedup_merge() -> None:
    base = OmegaConf.create({"rule_value": 0, "choices": [False, "x", "${rule_value}"]})
    overlay = OmegaConf.create({"choices": [0, False, "x", 5]})

    OmegaConf.merge(base, overlay, dedup=True)

    assert list(base["choices"]) == [False, "x", 0]
    assert base["choices"]._content[2]._value() == "${rule_value}"
    assert OmegaConf.to_yaml(base).count("${rule_value}") == 1
    assert list(overlay["choices"]) == [0, False, "x", 5]


def test_merge_with_instance_option() -> None:
    target = OmegaConf.create(["x", False])
    target.merge_with(OmegaConf.create(["x", 0, True]), list_merge="dedupe_by_type")

    assert typed_projection(target) == [
        ["str", "x"],
        ["bool", False],
        ["int", 0],
        ["bool", True],
    ]

    target_bool = OmegaConf.create(["x", False])
    target_bool.merge_with(OmegaConf.create(["x", 0]), dedup=True)
    assert typed_projection(target_bool) == [
        ["str", "x"],
        ["bool", False],
        ["int", 0],
    ]


def test_invalid_list_merge_mode_raises() -> None:
    with pytest.raises(ValueError, match="Unsupported list_merge mode"):
        OmegaConf.merge(
            OmegaConf.create([1]),
            OmegaConf.create([2]),
            list_merge="nope",
        )

    with pytest.raises(TypeError, match="unexpected keyword argument"):
        OmegaConf.merge(
            OmegaConf.create([1]),
            OmegaConf.create([2]),
            totally_unknown=True,
        )


def test_unsafe_merge_supports_dedup_option() -> None:
    base = OmegaConf.create(["x", False])
    overlay = OmegaConf.create(["x", 0])
    merged = OmegaConf.unsafe_merge(base, overlay, dedup=True)

    assert typed_projection(merged) == [["str", "x"], ["bool", False], ["int", 0]]
