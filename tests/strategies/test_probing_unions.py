from enum import Enum
from typing import Union

import pytest
from attrs import define

from cattrs import BaseConverter, Converter, StructureAmbiguityError, transform_error
from cattrs.strategies import (
    configure_tagged_union,
    configure_probing_union,
    is_probeable_hook,
    mark_probeable,
)


@define
class Count:
    count: int


@define
class Note:
    note: str


class Color(Enum):
    RED = "red"


@define
class TaggedNote:
    note: Color


UNION = Union[Count, Note]


@pytest.mark.parametrize("converter_cls", [BaseConverter, Converter], indirect=True)
def test_single_candidate_succeeds(converter: BaseConverter) -> None:
    """Only one legal candidate means that candidate wins directly."""
    configure_probing_union(UNION, converter)

    assert converter.structure({"count": 1}, UNION) == Count(1)
    assert converter.structure({"note": "hello"}, UNION) == Note("hello")


@pytest.mark.parametrize("converter_cls", [BaseConverter, Converter], indirect=True)
@pytest.mark.parametrize(
    "ordered",
    [Union[Count, Note], Union[Note, Count]],
    ids=["count-first", "note-first"],
)
def test_two_legal_candidates_is_order_independent(
    converter: BaseConverter, ordered
) -> None:
    """Two valid candidates report ambiguity regardless of declaration order."""
    configure_probing_union(ordered, converter)

    with pytest.raises(StructureAmbiguityError) as exc_info:
        converter.structure({"count": 1, "note": "hello"}, ordered)

    error = exc_info.value
    assert set(error.candidates) == {Count, Note}
    # The original payload is retained verbatim for correction.
    assert error.payload == {"count": 1, "note": "hello"}


@pytest.mark.parametrize("converter_cls", [BaseConverter, Converter], indirect=True)
def test_each_hook_runs_at_most_once(converter: BaseConverter) -> None:
    """Each hook runs at most once; the winner is never executed a second time."""
    invocations = []
    preparations = []

    def counting_count_hook(val, cl):
        invocations.append(Count)
        preparations.append(Count)
        return cl(val["count"])

    def counting_note_hook(val, cl):
        invocations.append(Note)
        preparations.append(Note)
        if "note" not in val:
            raise KeyError("note")
        return cl(val["note"])

    converter.register_structure_hook(Count, counting_count_hook)
    converter.register_structure_hook(Note, counting_note_hook)
    configure_probing_union(UNION, converter)

    result = converter.structure({"count": 7}, UNION)

    assert result == Count(7)
    # Both candidates are probed once to decide, but neither runs twice.
    assert sorted(invocations, key=lambda cl: cl.__name__) == [Count, Note]
    assert preparations.count(Count) == 1

    # A second structuring again invokes each hook exactly once, never twice.
    invocations.clear()
    converter.structure({"note": "x"}, UNION)
    assert sorted(invocations, key=lambda cl: cl.__name__) == [Count, Note]


def test_failure_exceptions_keep_field_locations() -> None:
    """When both sides fail, each candidate explains its own field location."""
    # Field-level notes are produced by the generated Converter hooks under
    # detailed validation; BaseConverter raises bare attribute errors.
    converter = Converter(detailed_validation=True)
    failing_union = Union[Count, TaggedNote]
    configure_probing_union(failing_union, converter)

    # count is not an int, and note is not a legal Color: both sides fail.
    payload = {"count": "bad", "note": "green"}
    with pytest.raises(StructureAmbiguityError) as exc_info:
        converter.structure(payload, failing_union)

    error = exc_info.value
    assert error.candidates == []
    assert error.payload is payload
    assert len(error.candidate_errors) == 2

    count_messages = transform_error(error.candidate_errors[0])
    note_messages = transform_error(error.candidate_errors[1])
    assert any(path.endswith(".count") for path in count_messages)
    assert any(path.endswith(".note") for path in note_messages)


@pytest.mark.parametrize("converter_cls", [BaseConverter, Converter], indirect=True)
def test_probeable_marker_is_opt_in(converter: BaseConverter) -> None:
    """Unmarked dynamic hooks get an explicit error in strict probe mode."""
    def count_hook(val, cl):
        return cl(val["count"])

    def note_hook(val, cl):
        return cl(val["note"])

    assert not is_probeable_hook(count_hook)

    with pytest.raises(TypeError):
        configure_probing_union(UNION, converter, require_probeable=True)

    converter.register_structure_hook(Count, mark_probeable(count_hook))
    assert is_probeable_hook(converter.get_structure_hook(Count))

    # Note is still unmarked, so configuration keeps failing loudly.
    with pytest.raises(TypeError):
        configure_probing_union(UNION, converter, require_probeable=True)

    converter.register_structure_hook(Note, mark_probeable(note_hook))
    configure_probing_union(UNION, converter, require_probeable=True)
    assert converter.structure({"count": 2}, UNION) == Count(2)


def test_mark_probeable_rejects_unmarkable_builtin() -> None:
    """Bound-method builtin hooks cannot carry the marker and fail clearly."""
    converter = BaseConverter()
    with pytest.raises(TypeError):
        mark_probeable(converter.get_structure_hook(Count))


@pytest.mark.parametrize("converter_cls", [BaseConverter, Converter], indirect=True)
def test_legacy_structuring_keeps_auto_disambiguation(
    converter: BaseConverter,
) -> None:
    """Converters that never opt into probing keep the original auto behavior."""
    # No configure_probing_union call: shape-based disambiguation is untouched.
    assert converter.structure({"count": 1}, UNION) == Count(1)
    assert converter.structure({"note": "x"}, UNION) == Note("x")


@pytest.mark.parametrize("converter_cls", [BaseConverter, Converter], indirect=True)
def test_non_union_is_rejected(converter: BaseConverter) -> None:
    with pytest.raises(TypeError):
        configure_probing_union(Count, converter)


@pytest.mark.parametrize("converter_cls", [BaseConverter, Converter], indirect=True)
def test_tagged_union_semantics_remain_tag_driven(
    converter: BaseConverter,
) -> None:
    """A tagged union keeps branching on the tag instead of probing content."""
    @define
    class Label:
        label: str

    tagged_union = Union[Count, Label]
    configure_tagged_union(tagged_union, converter, tag_name="_type")
    configure_probing_union(UNION, converter)

    # Both fields are present, but the tag decides the branch unambiguously.
    assert converter.structure(
        {"_type": "Label", "count": 1, "label": "z"}, tagged_union
    ) == Label("z")
    assert converter.structure(
        {"_type": "Count", "count": 4, "label": "z"}, tagged_union
    ) == Count(4)

    # The separate historical union still reports content ambiguity.
    with pytest.raises(StructureAmbiguityError):
        converter.structure({"count": 1, "note": "x"}, UNION)
