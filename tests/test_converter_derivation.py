"""Tests for deriving converters and re-binding their hooks.

These tests model a company keeping two slightly different conventions for the
same contract types. A derived converter is forked from a default one and gets
a new way to read a business field; the parent converter must keep its original
interpretation, nested and recursive objects must follow the convention of the
converter actually doing the reading, and hooks bound to a confirmed batch must
keep replaying the version that was current when the batch was booked.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import List, Union

from attrs import define

from cattrs import BaseConverter, Converter
from cattrs.gen import make_dict_structure_fn, make_dict_unstructure_fn, override
from cattrs.strategies import configure_tagged_union


def old_code_hook(value, _):
    """The default convention: a bare code string is read as an int."""
    return int(value) if isinstance(value, str) else value


def new_code_hook(value, _):
    """The derived convention: code ``"004"`` means ``104``."""
    if value == "004":
        return 104
    return int(value) if isinstance(value, str) else value


def v3_code_hook(value, _):
    """A third convention used when chaining another derivation."""
    if value == "004":
        return 204
    return int(value) if isinstance(value, str) else value


@define
class Record:
    code: int
    amount: float


@define
class Batch:
    records: List[Record]


RAW_BATCH = {
    "records": [
        {"code": "004", "amount": "1.50"},
        {"code": "005", "amount": "2.25"},
    ]
}


def _make_default():
    converter = Converter()
    converter.register_structure_hook(int, old_code_hook)
    return converter


def test_derived_code_rule_does_not_change_parent():
    """The new code reading is scoped to the derived converter."""
    parent = _make_default()
    parent.structure(RAW_BATCH, Batch)

    derived = parent.copy()
    derived.register_structure_hook(int, new_code_hook)

    assert derived.structure("004", int) == 104
    assert derived.structure(RAW_BATCH, Batch) == Batch(
        [Record(104, 1.5), Record(5, 2.25)]
    )

    # The same request on the parent still uses the old convention.
    assert parent.structure("004", int) == 4
    assert parent.structure(RAW_BATCH, Batch) == Batch(
        [Record(4, 1.5), Record(5, 2.25)]
    )


def test_nested_objects_follow_the_reading_converter():
    """Already-generated nested hooks are re-anchored on the fork."""
    parent = _make_default()
    # Fully exercise the parent first, so every nested hook is generated.
    assert parent.structure(RAW_BATCH, Batch) == Batch(
        [Record(4, 1.5), Record(5, 2.25)]
    )

    derived = parent.copy()
    derived.register_structure_hook(int, new_code_hook)

    assert derived.structure(RAW_BATCH, Batch) == Batch(
        [Record(104, 1.5), Record(5, 2.25)]
    )
    assert parent.structure(RAW_BATCH, Batch) == Batch(
        [Record(4, 1.5), Record(5, 2.25)]
    )


def test_manual_field_override_keeps_its_own_handling():
    """A dedicated hand-written field hook stays effective on the fork."""
    parent = Converter()
    parent.register_structure_hook(int, old_code_hook)
    parent.register_structure_hook(
        Record,
        make_dict_structure_fn(
            Record,
            parent,
            amount=override(struct_hook=lambda value, _: round(float(value), 2)),
        ),
    )
    parent.structure(RAW_BATCH, Batch)

    derived = parent.copy()
    derived.register_structure_hook(int, new_code_hook)

    result = derived.structure(RAW_BATCH, Batch)
    assert [record.code for record in result.records] == [104, 5]
    # The dedicated money hook is still the one used for amount.
    assert [record.amount for record in result.records] == [1.5, 2.25]


def test_nested_attrs_type_and_field_override_together():
    """Re-anchoring reaches nested classes while keeping dedicated hooks."""
    parent = Converter()
    parent.register_structure_hook(int, old_code_hook)
    parent.register_structure_hook(
        NestedOuter,
        make_dict_structure_fn(
            NestedOuter,
            parent,
            label=override(struct_hook=lambda value, _: value.upper()),
        ),
    )
    parent.structure(
        {"items": [{"code": "004"}], "label": "hi"}, NestedOuter
    )

    derived = parent.copy()
    derived.register_structure_hook(int, new_code_hook)

    result = derived.structure(
        {"items": [{"code": "004"}], "label": "hi"}, NestedOuter
    )
    assert result.items == [NestedInner(104)]
    assert result.label == "HI"


def test_reregistering_a_hook_only_affects_later_requests():
    """Previously produced objects stay reviewable after a new registration."""
    parent = _make_default()
    derived = parent.copy()
    derived.register_structure_hook(int, new_code_hook)

    first = derived.structure(RAW_BATCH, Batch)
    assert first.records[0].code == 104

    # Modify the existing registration again on the same converter.
    derived.register_structure_hook(int, v3_code_hook)
    second = derived.structure(RAW_BATCH, Batch)

    assert second.records[0].code == 204
    # The object produced by the earlier request is untouched.
    assert first.records[0].code == 104
    # The parent is still on its original convention.
    assert parent.structure(RAW_BATCH, Batch).records[0].code == 4


def test_confirmed_batch_replays_its_booked_version():
    """A hook captured at booking time keeps the old convention afterwards."""
    parent = _make_default()
    parent.structure(RAW_BATCH, Batch)

    booked_hook = parent.get_structure_hook(Batch)
    booked = booked_hook(RAW_BATCH, Batch)
    assert booked.records[0].code == 4

    derived = parent.copy()
    derived.register_structure_hook(int, new_code_hook)
    assert derived.structure(RAW_BATCH, Batch).records[0].code == 104

    replayed = booked_hook(RAW_BATCH, Batch)
    assert replayed == booked
    assert replayed.records[0].code == 4


@define
class Node:
    code: int
    children: List["Node"]


RECURSIVE_RAW = {
    "code": "004",
    "children": [
        {"code": "004", "children": []},
        {
            "code": "007",
            "children": [{"code": "004", "children": []}],
        },
    ],
}


@define
class NestedInner:
    code: int


@define
class NestedOuter:
    items: List[NestedInner]
    label: str


def test_recursive_graph_uses_one_consistent_convention():
    """Recursive and re-nested types never mix old and new readings."""
    parent = Converter()
    parent.register_structure_hook(int, old_code_hook)
    parent.register_structure_hook(Node, make_dict_structure_fn(Node, parent))
    parent.structure(RECURSIVE_RAW, Node)

    derived = parent.copy()
    derived.register_structure_hook(int, new_code_hook)

    result = derived.structure(RECURSIVE_RAW, Node)
    assert result.code == 104
    assert [child.code for child in result.children] == [104, 7]
    assert result.children[1].children[0].code == 104

    # The booked hook keeps the old version throughout the graph.
    booked_hook = parent.get_structure_hook(Node)
    booked = booked_hook(RECURSIVE_RAW, Node)
    assert booked.code == 4
    assert booked.children[0].code == 4
    assert booked.children[1].children[0].code == 4


def test_chained_derivations_keep_each_generation_isolated():
    """Forking a fork never leaves an older parent half-updated."""
    parent = _make_default()
    parent.structure(RAW_BATCH, Batch)

    first = parent.copy()
    first.register_structure_hook(int, new_code_hook)

    second = first.copy()
    second.register_structure_hook(int, v3_code_hook)

    assert second.structure(RAW_BATCH, Batch).records[0].code == 204
    assert first.structure(RAW_BATCH, Batch).records[0].code == 104
    assert parent.structure(RAW_BATCH, Batch).records[0].code == 4

    # Re-registering on the middle generation cannot touch the others.
    first.register_structure_hook(int, old_code_hook)
    assert first.structure(RAW_BATCH, Batch).records[0].code == 4
    assert second.structure(RAW_BATCH, Batch).records[0].code == 204
    assert parent.structure(RAW_BATCH, Batch).records[0].code == 4


def test_derived_unstructure_hook_tracks_its_own_converter():
    """The unstructure side is re-anchored symmetrically."""

    @define
    class Item:
        value: int

    parent = Converter()
    parent.register_unstructure_hook(Item, make_dict_unstructure_fn(Item, parent))
    assert parent.unstructure(Item(1)) == {"value": 1}

    derived = parent.copy()
    derived.register_unstructure_hook(int, lambda value: value + 1000)

    assert derived.unstructure(Item(1)) == {"value": 1001}
    assert parent.unstructure(Item(1)) == {"value": 1}


@define
class ContractV1:
    type: str = "v1"
    code: int = 0


@define
class ContractV2:
    type: str = "v2"
    code: int = 0


Contract = Union[ContractV1, ContractV2]


def test_union_structure_hook_survives_copy():
    """Manually registered union disambiguation is carried onto the fork."""
    parent = Converter()

    def disambiguate(value, _):
        cls = ContractV2 if value.get("type") == "v2" else ContractV1
        return cls(value.get("type"), int(value["code"]))

    parent.register_structure_hook(Contract, disambiguate)
    assert parent.structure({"type": "v2", "code": "004"}, Contract) == ContractV2(
        "v2", 4
    )

    derived = parent.copy()
    assert Contract in derived._union_struct_registry
    assert derived.structure({"type": "v2", "code": "004"}, Contract) == ContractV2(
        "v2", 4
    )

    # Re-matching the branch on the fork uses its own current configuration.
    def v2_also_for_x(value, _):
        cls = ContractV2 if value.get("type") in ("v2", "x") else ContractV1
        return cls(value.get("type"), int(value["code"]))

    derived.register_structure_hook(Contract, v2_also_for_x)
    assert derived.structure({"type": "x", "code": "9"}, Contract) == ContractV2(
        "x", 9
    )
    assert parent.structure({"type": "v2", "code": "9"}, Contract) == ContractV2(
        "v2", 9
    )


def test_tagged_union_survives_copy():
    """The tagged union strategy keeps working after the converter is forked."""
    parent = Converter()
    configure_tagged_union(Contract, parent)

    payload = parent.unstructure(ContractV1("v1", 1), Contract)
    derived = parent.copy()

    assert derived.unstructure(ContractV1("v1", 1), Contract) == payload
    assert derived.structure(payload, Contract) == ContractV1("v1", 1)


def test_pure_hand_written_hook_is_copied_verbatim():
    """Hooks without generated markers keep their explicit precedence."""

    @define
    class Plain:
        value: int

    parent = Converter()

    def always_seven(value, _):
        return Plain(7)

    parent.register_structure_hook(Plain, always_seven)
    assert parent.structure({"value": 1}, Plain) == Plain(7)

    derived = parent.copy()
    # The exact hand-written hook is preserved on the fork.
    assert derived._structure_func._single_dispatch.registry[Plain] is always_seven
    assert derived.structure({"value": 1}, Plain) == Plain(7)


def test_manual_hook_on_fork_overrides_regenerating_factory():
    """An explicit hook registered on the fork wins over the generated one."""
    parent = Converter()
    parent.register_structure_hook(Record, make_dict_structure_fn(Record, parent))
    parent.structure(RAW_BATCH, Batch)

    derived = parent.copy()
    derived.register_structure_hook(Record, lambda value, _: Record(999, 0.0))

    assert derived.structure(RAW_BATCH["records"][0], Record) == Record(999, 0.0)
    # The parent's generated behavior is untouched.
    assert parent.structure(RAW_BATCH["records"][0], Record) == Record(4, 1.5)


def test_dataclass_generated_hook_is_reanchored():
    """The re-anchoring covers dataclasses as well as attrs classes."""

    @dataclass
    class DcRecord:
        code: int

    parent = Converter()
    parent.register_structure_hook(int, old_code_hook)
    parent.register_structure_hook(DcRecord, make_dict_structure_fn(DcRecord, parent))
    parent.structure({"code": "004"}, DcRecord)

    derived = parent.copy()
    derived.register_structure_hook(int, new_code_hook)

    assert derived.structure({"code": "004"}, DcRecord) == DcRecord(104)
    assert parent.structure({"code": "004"}, DcRecord) == DcRecord(4)


def test_base_converter_runtime_dispatch():
    """BaseConverter already dispatches attributes at runtime per request."""
    from attrs import resolve_types

    @define
    class SimpleRecord:
        code: int
        amount: float

    resolve_types(SimpleRecord)
    parent = BaseConverter()
    parent.register_structure_hook(int, old_code_hook)
    parent.register_structure_hook(float, lambda value, _: float(value))
    parent.structure({"code": "5", "amount": "1.0"}, SimpleRecord)

    derived = parent.copy()
    derived.register_structure_hook(int, new_code_hook)

    assert derived.structure(
        {"code": "004", "amount": "1.0"}, SimpleRecord
    ) == SimpleRecord(104, 1.0)
    assert parent.structure(
        {"code": "004", "amount": "1.0"}, SimpleRecord
    ) == SimpleRecord(4, 1.0)
