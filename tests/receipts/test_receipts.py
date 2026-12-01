"""Tests for the explicit, version-compatible tuple receipt entry point."""

from __future__ import annotations

from copy import deepcopy

import pytest

from cattrs import Converter
from cattrs.receipts import (
    Extension,
    Field,
    OPTIONAL,
    PositionError,
    ReceiptBook,
    ReceiptIngestError,
    ReceiptSchema,
    ReceiptValidationError,
    SourceRef,
)


@pytest.fixture()
def book() -> ReceiptBook:
    return ReceiptBook(Converter())


@pytest.fixture()
def legacy_schema() -> ReceiptSchema:
    return ReceiptSchema(
        "checks",
        1,
        tuple[int, str],
        (Field(0, "quantity", int), Field(1, "status", str)),
    )


@pytest.fixture()
def new_schema() -> ReceiptSchema:
    return ReceiptSchema(
        "checks",
        2,
        tuple[int, str, str],
        (
            Field(0, "quantity", int),
            Field(1, "status", str),
            Field(2, "review", str, promote_from="review"),
        ),
    )


def test_compatible_ingest_reads_known_slots_and_keeps_extensions(
    book: ReceiptBook, legacy_schema: ReceiptSchema
) -> None:
    book.register(legacy_schema)
    receipt = book.ingest(["7", "ok", {"review": "A"}, None], legacy_schema)

    assert receipt.get("quantity") == 7
    assert receipt.get("status") == "ok"
    assert receipt.read_extension(2) == {"review": "A"}
    assert receipt.read_extension(3) is None
    assert [extension.index for extension in receipt.extensions] == [2, 3]
    assert receipt.extension_at(2).source.kind == "legacy_extension"


def test_editing_quantity_preserves_extension_order(
    book: ReceiptBook, legacy_schema: ReceiptSchema
) -> None:
    book.register(legacy_schema)
    receipt = book.ingest(["7", "ok", {"review": "A"}, None], legacy_schema)

    receipt.set("quantity", 8)

    assert book.export(receipt) == (8, "ok", {"review": "A"}, None)


def test_extensions_are_heterogeneous_and_writable(
    book: ReceiptBook, legacy_schema: ReceiptSchema
) -> None:
    payload = {"review": "A"}
    book.register(legacy_schema)
    receipt = book.ingest(["7", "ok", payload, None, 4.5], legacy_schema)

    receipt.write_extension(4, 9.25)

    exported = book.export(receipt)
    assert exported[4] == 9.25
    assert exported[2] == {"review": "A"}
    assert isinstance(exported[4], float)


def test_missing_or_invalid_slot_reports_its_physical_position(
    book: ReceiptBook, legacy_schema: ReceiptSchema
) -> None:
    book.register(legacy_schema)

    with pytest.raises(ReceiptIngestError) as missing:
        book.ingest(["7"], legacy_schema, "rec-missing")
    assert missing.value.positions == (1,)
    assert missing.value.errors[0].reason == "missing slot"

    with pytest.raises(ReceiptIngestError) as invalid:
        book.ingest([7, 9], legacy_schema, "rec-invalid")
    assert invalid.value.positions == (1,)
    assert "str" in invalid.value.errors[0].expected


def test_strict_fallback_uses_separate_cached_hook(
    book: ReceiptBook, legacy_schema: ReceiptSchema
) -> None:
    book.register(legacy_schema)
    long_input = ["7", "ok", {"review": "A"}, None]

    receipt = book.ingest(long_input, legacy_schema)
    assert book.export(receipt) == (7, "ok", {"review": "A"}, None)

    seen_by_strict: list[object] = []
    original_strict = book._hooks.strict(legacy_schema)

    def spying_strict(obj: object) -> object:
        seen_by_strict.append(obj)
        return original_strict(obj)

    book._hooks._cache[book._hooks.cache_key(legacy_schema, "strict")] = spying_strict

    with pytest.raises(ReceiptIngestError):
        book.ingest([7], legacy_schema)
    assert seen_by_strict == [[7]]

    # The strict hook still rejects long inputs of its own accord.
    with pytest.raises(ReceiptValidationError) as exc:
        original_strict(long_input)
    assert exc.value.positions == (2,)


def test_snapshot_isolates_retained_material_from_later_mutation(
    book: ReceiptBook, legacy_schema: ReceiptSchema
) -> None:
    source = {"review": "A"}
    book.register(legacy_schema)
    raw = ["7", "ok", source, None]
    receipt = book.ingest(raw, legacy_schema)

    raw[2]["review"] = "MUTATED"
    source["review"] = "MUTATED-AGAIN"

    assert receipt.read_extension(2) == {"review": "A"}
    assert book.record(receipt.record_id).raw_snapshot[2] == {"review": "A"}
    assert book.export(receipt) == (7, "ok", {"review": "A"}, None)


def test_failed_ingest_is_still_findable_by_record_id(
    book: ReceiptBook, legacy_schema: ReceiptSchema
) -> None:
    book.register(legacy_schema)

    with pytest.raises(ReceiptIngestError) as exc:
        book.ingest([None, "ok"], legacy_schema, "rec-fail")

    assert exc.value.record_id == "rec-fail"
    entry = book.record("rec-fail")
    assert entry.ok is False
    assert entry.raw_snapshot == (None, "ok")
    assert entry.errors[0].index == 0
    assert entry.receipt is None


def test_promotion_restores_review_from_original_snapshot(
    book: ReceiptBook,
    legacy_schema: ReceiptSchema,
    new_schema: ReceiptSchema,
) -> None:
    book.register(legacy_schema)
    book.register(new_schema)
    legacy = book.ingest(["7", "ok", {"review": "A"}, None], legacy_schema)

    upgraded = book.upgrade(legacy, new_schema)
    assert upgraded.get("review") == "A"
    assert upgraded.sources("review")[0].source.kind == "legacy_extension"

    # An old client only touches the first two slots.
    roundtrip = book.convert(upgraded, legacy_schema)
    roundtrip.set("quantity", 8)
    assert roundtrip.read_extension(2) == {"review": "A"}

    re_upgraded = book.convert(roundtrip, new_schema)
    assert re_upgraded.get("review") == "A"
    assert book.export(re_upgraded) == (8, "ok", "A", None)


def test_conflicting_formal_review_keeps_both_verifiable_sources(
    book: ReceiptBook,
    legacy_schema: ReceiptSchema,
    new_schema: ReceiptSchema,
) -> None:
    book.register(legacy_schema)
    book.register(new_schema)
    legacy = book.ingest(["7", "ok", {"review": "A"}, None], legacy_schema)
    upgraded = book.upgrade(legacy, new_schema)

    official = SourceRef("official_document", "second dossier")
    upgraded.register_external("review", "B", official)

    values = {entry.value: entry.source for entry in upgraded.sources("review")}
    assert set(values) == {"A", "B"}
    # No last-write-wins: the working slot still holds the legacy value.
    assert upgraded.get("review") == "A"

    upgraded.adopt("review", official)
    assert upgraded.get("review") == "B"
    exported = book.export(upgraded)
    assert exported == (7, "ok", "B", None)
    assert len(exported) == 4
    assert exported[3] is None
    # Both origins remain auditable after adoption.
    assert {entry.value for entry in upgraded.sources("review")} == {"A", "B"}


def test_same_tuple_type_other_table_does_not_share_cache_or_promotion(
    book: ReceiptBook,
    legacy_schema: ReceiptSchema,
    new_schema: ReceiptSchema,
) -> None:
    other = ReceiptSchema(
        "other_table",
        2,
        tuple[int, str, str],
        (
            Field(0, "quantity", int),
            Field(1, "status", str),
            # No promotion convention on this table, even at the same position.
            Field(2, "review", str),
        ),
    )
    book.register(legacy_schema)
    book.register(new_schema)
    book.register(other)

    legacy = book.ingest(["7", "ok", {"review": "A"}, None], legacy_schema)
    promoted = book.upgrade(legacy, new_schema)
    assert promoted.get("review") == "A"

    other_receipt = book.ingest(["7", "ok", "note", None], other)
    assert other_receipt.read_extension(3) is None
    assert other_receipt.get("review") == "note"
    assert book._hooks.cache_key(new_schema, "compatible") != book._hooks.cache_key(
        other, "compatible"
    )
    # Force both modes for both tables into existence; every key is distinct
    # and carries the table, so the same tuple type never shares a hook.
    for schema in (new_schema, other):
        book._hooks.compatible(schema)
        book._hooks.strict(schema)
    keys = set(book._hooks._cache)
    for mode in ("compatible", "strict"):
        checks_key = book._hooks.cache_key(new_schema, mode)
        other_key = book._hooks.cache_key(other, mode)
        assert checks_key != other_key
        assert checks_key in keys and other_key in keys
        assert book._hooks._cache[checks_key] is not book._hooks._cache[other_key]


def test_optional_slot_allows_explicit_none(book: ReceiptBook) -> None:
    schema = ReceiptSchema(
        "nullable",
        1,
        tuple[int, str, object],
        (
            Field(0, "quantity", int),
            Field(1, "status", str),
            Field(2, "remark", (str, OPTIONAL)),
        ),
    )
    receipt = book.ingest([1, "ok", None], schema)
    assert receipt.get("remark") is None
    assert book.export(receipt) == (1, "ok", None)


def test_boolean_is_not_an_integer(book: ReceiptBook, legacy_schema: ReceiptSchema) -> None:
    book.register(legacy_schema)
    with pytest.raises(ReceiptIngestError) as exc:
        book.ingest([True, "ok"], legacy_schema)
    assert exc.value.positions == (0,)


def test_multiple_position_errors_are_sorted(
    book: ReceiptBook, legacy_schema: ReceiptSchema
) -> None:
    book.register(legacy_schema)
    with pytest.raises(ReceiptIngestError) as exc:
        book.ingest([None, 5, "extra"], legacy_schema)
    # Extra element first internally, but reported positions stay ascending.
    assert exc.value.positions == (0, 1, 2)


def test_schema_rejects_noncontiguous_positions() -> None:
    with pytest.raises(ValueError):
        ReceiptSchema(
            "bad",
            1,
            tuple[int, str],
            (Field(0, "quantity", int), Field(2, "status", str)),
        )


def test_extension_writes_are_copied(
    book: ReceiptBook, legacy_schema: ReceiptSchema
) -> None:
    book.register(legacy_schema)
    receipt = book.ingest(["7", "ok", {"review": "A"}, None], legacy_schema)
    replacement = {"nested": [1, 2]}
    receipt.write_extension(2, replacement)
    replacement["nested"].append(3)

    assert receipt.read_extension(2) == {"nested": [1, 2]}
    assert isinstance(receipt.extension_at(2), Extension)


def test_export_uses_registered_schema_versions(
    book: ReceiptBook,
    legacy_schema: ReceiptSchema,
    new_schema: ReceiptSchema,
) -> None:
    book.register(legacy_schema)
    book.register(new_schema)
    legacy = book.ingest(["7", "ok", {"review": "A"}, None], legacy_schema)

    assert book.export(legacy, legacy_schema) == (7, "ok", {"review": "A"}, None)
    upgraded = book.upgrade(legacy, new_schema)
    assert book.export(upgraded, new_schema) == (7, "ok", "A", None)


def test_cross_table_conversion_is_rejected(
    book: ReceiptBook,
    legacy_schema: ReceiptSchema,
    new_schema: ReceiptSchema,
) -> None:
    foreign = ReceiptSchema(
        "foreign",
        2,
        tuple[int, str, str],
        (
            Field(0, "quantity", int),
            Field(1, "status", str),
            Field(2, "review", str),
        ),
    )
    book.register(legacy_schema)
    book.register(new_schema)
    book.register(foreign)
    legacy = book.ingest(["7", "ok", {"review": "A"}, None], legacy_schema)
    receipt = book.upgrade(legacy, new_schema)

    with pytest.raises(ValueError):
        book.convert(receipt, foreign)


def test_position_error_is_exposed(legacy_schema: ReceiptSchema) -> None:
    error = PositionError(1, "str", "missing slot")
    assert (error.index, error.expected, error.reason) == (1, "str", "missing slot")
    assert deepcopy(error) == error
