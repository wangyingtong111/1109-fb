"""Tests for converter-driven custom ``typing.Annotated`` metadata.

The metadata describes the *external* measurement convention of a field while
the model keeps plain integers internally. Each converter owns the rules for a
metadata marker, so the same annotation can be versioned differently by two
converters without coupling the model to a serialization policy.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Annotated, Generic, TypedDict, TypeVar, Union

import pytest
from attrs import define, frozen

from cattrs import AnnotatedMetadata, BaseConverter, Converter
from cattrs.gen import make_dict_structure_fn, make_dict_unstructure_fn, override


@frozen
class Unit(AnnotatedMetadata):
    """A field measured in chunks of ``minutes_per_unit`` external minutes."""

    minutes_per_unit: int


TEN_MINUTES = Unit(10)
FIFTEEN_MINUTES = Unit(15)

Labor = Annotated[int, TEN_MINUTES]


@define
class Work:
    labor: Labor
    parts: int


def _register_unit(converter: Converter, converter_factor: int | None = None) -> None:
    def factor(metadata: Unit) -> int:
        return (
            metadata.minutes_per_unit
            if converter_factor is None
            else converter_factor
        )

    converter.register_annotated_metadata_hook(
        Unit,
        unstructure_hook_factory=lambda meta, _c: (
            lambda value: value // factor(meta)
        ),
        structure_hook_factory=lambda meta, _c: (
            lambda value, _: value * factor(meta)
        ),
    )


@pytest.fixture
def converter() -> Converter:
    c = Converter()
    _register_unit(c)
    return c


def test_basic_roundtrip(converter: Converter):
    """labor is read in 10-minute units but stored as minutes; parts are counts."""
    structured = converter.structure({"labor": 3, "parts": 3}, Work)
    assert structured == Work(labor=30, parts=3)
    assert converter.unstructure(structured) == {"labor": 3, "parts": 3}


def test_in_a_collection(converter: Converter):
    structured = converter.structure([{"labor": 3, "parts": 3}], list[Work])
    assert structured == [Work(30, 3)]
    assert converter.unstructure(structured) == [{"labor": 3, "parts": 3}]


T = TypeVar("T")


@define
class Contract(Generic[T]):
    item: T


def test_in_a_generic_derivation(converter: Converter):
    structured = converter.structure(
        {"item": {"labor": 3, "parts": 3}}, Contract[Work]
    )
    assert structured.item == Work(30, 3)
    assert converter.unstructure(structured) == {
        "item": {"labor": 3, "parts": 3}
    }


@define
class Note:
    text: str


def test_in_a_union(converter: Converter):
    structured = converter.structure({"labor": 3, "parts": 3}, Union[Work, Note])
    assert structured == Work(30, 3)
    assert converter.unstructure(structured) == {"labor": 3, "parts": 3}


def test_two_converters_own_their_versions():
    """The same annotation follows each converter's own version rule."""
    ten = Converter()
    _register_unit(ten, converter_factor=10)
    fifteen = Converter()
    _register_unit(fifteen, converter_factor=15)

    assert ten.structure({"labor": 3, "parts": 3}, Work) == Work(30, 3)
    assert fifteen.structure({"labor": 3, "parts": 3}, Work) == Work(45, 3)

    assert ten.unstructure(Work(30, 3)) == {"labor": 3, "parts": 3}
    assert fifteen.unstructure(Work(45, 3)) == {"labor": 3, "parts": 3}

    # Pre-built fast hooks are per converter and never shared.
    assert ten.get_structure_hook(Work) is not fifteen.get_structure_hook(Work)


def test_unregistered_metadata_is_inert():
    """A marker without a registered rule leaves the field on default behavior."""
    bare = Converter()
    assert bare.structure({"labor": 3, "parts": 3}, Work) == Work(3, 3)
    assert bare.unstructure(Work(3, 3)) == {"labor": 3, "parts": 3}


def test_legacy_override_order_on_plain_model():
    """Old explicit overrides keep working on models without unit metadata."""

    @define
    class Plain:
        a: int
        b: int

    c = Converter()
    c.register_unstructure_hook(
        Plain, make_dict_unstructure_fn(Plain, c, a=override(rename="aa"))
    )
    c.register_structure_hook(
        Plain, make_dict_structure_fn(Plain, c, a=override(rename="aa"))
    )

    assert c.unstructure(Plain(1, 2)) == {"aa": 1, "b": 2}
    assert c.structure({"aa": 1, "b": 2}, Plain) == Plain(1, 2)


def test_explicit_field_hook_takes_priority(converter: Converter):
    """An explicit per-field override wins over the metadata-derived hook."""

    @define
    class A:
        labor: Labor

    converter.register_structure_hook(
        A,
        make_dict_structure_fn(
            A, converter, labor=override(struct_hook=lambda value, _: value * 100)
        ),
    )
    converter.register_unstructure_hook(
        A,
        make_dict_unstructure_fn(
            A, converter, labor=override(unstruct_hook=lambda value: value + 1)
        ),
    )

    assert converter.structure({"labor": 3}, A) == A(300)
    assert converter.unstructure(A(30)) == {"labor": 31}


def test_annotated_override_still_wins_against_metadata(converter: Converter):
    """An inline override() next to custom metadata takes precedence."""

    @define
    class A:
        labor: Annotated[int, TEN_MINUTES, override(rename="work")]

    # The rename applies and the metadata hook still drives the value.
    assert converter.structure({"work": 3}, A) == A(30)
    assert converter.unstructure(A(30)) == {"work": 3}


Labor15 = Annotated[int, FIFTEEN_MINUTES]


@define
class Work15:
    labor: Labor15
    parts: int


@define
class Order:
    local: Work
    remote: Work15


def test_two_regions_in_one_order_use_their_own_protocols(converter: Converter):
    local = converter.structure({"labor": 3, "parts": 3}, Work)
    remote = converter.structure({"labor": 3, "parts": 3}, Work15)
    order = Order(local, remote)

    assert order.local == Work(30, 3)
    assert order.remote == Work15(45, 3)

    # Each sub-object is reversed through the version selected at read time.
    assert converter.unstructure(local) == {"labor": 3, "parts": 3}
    assert converter.unstructure(remote) == {"labor": 3, "parts": 3}


def test_changing_default_version_keeps_validated_interpretation():
    """A captured hook keeps its factor even after the converter default moves."""
    c = Converter()
    _register_unit(c, converter_factor=10)

    validated = c.structure({"labor": 3, "parts": 3}, Work)
    cached_hook = c.get_structure_hook(Work)

    # Re-register a different default version.
    _register_unit(c, converter_factor=15)

    assert cached_hook({"labor": 3, "parts": 3}, Work) == validated == Work(30, 3)


class WorkTD(TypedDict):
    labor: Annotated[int, TEN_MINUTES]
    parts: int


def test_typeddict_metadata_path(converter: Converter):
    structured = converter.structure({"labor": 3, "parts": 3}, WorkTD)
    assert structured == {"labor": 30, "parts": 3}
    assert converter.unstructure(structured, WorkTD) == {"labor": 3, "parts": 3}


class DerivedTD(TypedDict):
    # An explicit override only takes over this one path; parts stays a plain int.
    labor: Annotated[int, override(rename="labour")]
    parts: int


def test_typeddict_override_only_touches_that_path(converter: Converter):
    structured = converter.structure({"labour": 5, "parts": 7}, DerivedTD)
    assert structured == {"labor": 5, "parts": 7}
    assert converter.unstructure({"labor": 5, "parts": 7}, DerivedTD) == {
        "labour": 5,
        "parts": 7,
    }


def test_dataclass_supported(converter: Converter):
    @dataclass
    class DcWork:
        labor: Labor
        parts: int

    assert converter.structure({"labor": 3, "parts": 3}, DcWork) == DcWork(30, 3)
    assert converter.unstructure(DcWork(30, 3)) == {"labor": 3, "parts": 3}


def test_copy_preserves_metadata_rules(converter: Converter):
    copied = converter.copy()
    assert copied.structure({"labor": 3, "parts": 3}, Work) == Work(30, 3)
    assert copied.unstructure(Work(30, 3)) == {"labor": 3, "parts": 3}


def test_register_rejects_non_type():
    c = Converter()
    with pytest.raises(TypeError):
        c.register_annotated_metadata_hook(
            Unit(10), structure_hook_factory=lambda m, _c: (lambda v, _: v)
        )


def test_base_converter_registry_isolated():
    """BaseConverter stores the rules even though it generates no dict hooks."""
    c = BaseConverter()
    factory = lambda m, _c: (lambda v, _: v)  # noqa: E731
    c.register_annotated_metadata_hook(Unit, structure_hook_factory=factory)
    assert c._metadata_structure_hooks[Unit] is factory
    assert c._metadata_unstructure_hooks == {}
