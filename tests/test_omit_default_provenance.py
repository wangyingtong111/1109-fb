"""Source-aware sparse export and replay of context-dependent defaults.

These tests exercise the reconciliation "concise fields" scenario: a record
has a title (``label``) inherited from its own language through a
context-dependent default provider, plus ordinary fixed defaults (``count``).
The concise export keeps only the fields needed to rebuild the title; reading
derives it in the same context.  An explicitly submitted title equal to the
derived literal is a separate declaration and is preserved, and a concise
payload stays replayable with its export-time value and source after the
provider's mapping has moved on.
"""

from __future__ import annotations

import json

import attrs
import pytest

import cattrs
from cattrs.gen import (
    PROVENANCE_KEY,
    make_dict_structure_fn,
    make_dict_unstructure_fn,
    override,
    provenance_explain,
    provenance_report,
    provenance_wire,
)
from cattrs.gen.provenance import ProvenanceDict


def _make_receipt(calls: list[str] | None = None):
    calls = calls if calls is not None else []

    @attrs.define
    class Receipt:
        lang: str = "en"

        label: str = attrs.Factory(
            lambda self: (calls.append(self.lang), f"{self.lang}-name")[1],
            takes_self=True,
        )
        count: int = 0
        note: str = "fixed"

    return Receipt, calls


def test_derived_title_omitted_but_rebuilt_in_record_context():
    receipt_cls, calls = _make_receipt()
    converter = cattrs.Converter(omit_if_default=True)

    derived = converter.structure({"lang": "fr"}, receipt_cls)
    assert derived.label == "fr-name"
    assert calls == ["fr"]  # the provider ran once, during initialization

    payload = converter.unstructure(derived)
    # The business payload is exactly the reconstruction context.
    assert payload == {"lang": "fr"}
    assert isinstance(payload, ProvenanceDict)
    assert calls == ["fr"]  # output validation never re-evaluates the provider

    rebuilt = converter.structure({"lang": "fr"}, receipt_cls)
    assert (rebuilt.lang, rebuilt.label, rebuilt.count, rebuilt.note) == (
        "fr",
        "fr-name",
        0,
        "fixed",
    )


def test_manual_title_is_kept_even_under_sparse_export():
    receipt_cls, _ = _make_receipt()
    converter = cattrs.Converter(omit_if_default=True)

    manual = converter.structure({"lang": "fr", "label": "manual"}, receipt_cls)
    assert converter.unstructure(manual) == {"lang": "fr", "label": "manual"}


def test_explicit_same_value_is_kept_as_a_separate_declaration():
    receipt_cls, calls = _make_receipt()
    converter = cattrs.Converter(omit_if_default=True)

    derived = converter.structure({"lang": "fr"}, receipt_cls)
    calls.clear()
    explicit = converter.structure({"lang": "fr", "label": "fr-name"}, receipt_cls)
    assert explicit == derived

    start = len(calls)
    assert converter.unstructure(derived) == {"lang": "fr"}
    assert len(calls) - start == 0

    start = len(calls)
    assert converter.unstructure(explicit) == {"lang": "fr", "label": "fr-name"}
    # The explicit record's output must not invoke the side-effectful provider.
    assert len(calls) - start == 0


def test_critical_probe_main_and_edge_observables():
    """Mirror the critical-cattrs-03 acceptance probe under sparse mode."""
    calls: list[str] = []

    @attrs.define
    class Receipt:
        lang: str = "en"
        label: str = attrs.Factory(
            lambda self: (calls.append(self.lang), self.lang + "-name")[1],
            takes_self=True,
        )
        count: int = 0

    converter = cattrs.Converter(omit_if_default=True)

    def run(explicit: bool):
        data = {"lang": "fr"}
        if explicit:
            data["label"] = "fr-name"
        value = converter.structure(data, Receipt)
        start = len(calls)
        output = converter.unstructure(value)
        return [output, len(calls) - start] if explicit else output

    assert run(False) == {"lang": "fr"}
    assert run(True) == [{"lang": "fr", "label": "fr-name"}, 0]


def test_language_alias_round_trips_through_concise_format():
    @attrs.define
    class AliasedReceipt:
        lang: str = attrs.field(default="en", alias="language")
        label: str = attrs.Factory(lambda self: f"{self.lang}-name", takes_self=True)

    converter = cattrs.Converter(omit_if_default=True, use_alias=True)
    record = converter.structure({"language": "fr"}, AliasedReceipt)
    assert record.lang == "fr"
    assert converter.unstructure(record) == {"language": "fr"}
    rebuilt = converter.structure({"language": "fr"}, AliasedReceipt)
    assert rebuilt.label == "fr-name"

    explicit = converter.structure(
        {"language": "fr", "label": "fr-name"}, AliasedReceipt
    )
    # The title field still uses its attribute name as the key here; the
    # language alias only renames the context field.
    assert converter.unstructure(explicit) == {"language": "fr", "label": "fr-name"}


def test_renamed_contextual_field_keeps_explicit_declaration():
    @attrs.define
    class RenamedReceipt:
        lang: str = "en"
        title: str = attrs.Factory(lambda self: f"{self.lang}-name", takes_self=True)

    converter = cattrs.Converter(omit_if_default=True)
    converter.register_unstructure_hook(
        RenamedReceipt,
        make_dict_unstructure_fn(
            RenamedReceipt, converter, title=override(rename="label")
        ),
    )
    converter.register_structure_hook(
        RenamedReceipt,
        make_dict_structure_fn(
            RenamedReceipt, converter, title=override(rename="label")
        ),
    )

    derived = converter.structure({"lang": "fr"}, RenamedReceipt)
    explicit = converter.structure({"lang": "fr", "label": "fr-name"}, RenamedReceipt)

    assert converter.unstructure(derived) == {"lang": "fr"}
    assert converter.unstructure(explicit) == {"lang": "fr", "label": "fr-name"}
    assert converter.structure({"lang": "fr"}, RenamedReceipt).title == "fr-name"


def test_non_sparse_converter_emits_full_result():
    receipt_cls, _ = _make_receipt()
    converter = cattrs.Converter(omit_if_default=False)
    record = converter.structure({"lang": "fr"}, receipt_cls)
    assert converter.unstructure(record) == {
        "lang": "fr",
        "label": "fr-name",
        "count": 0,
        "note": "fixed",
    }


def test_explicit_always_output_override_still_wins():
    @attrs.define
    class Doc:
        lang: str = "en"
        label: str = attrs.Factory(lambda self: f"{self.lang}-name", takes_self=True)
        qty: int = 0

    converter = cattrs.Converter(omit_if_default=True)
    converter.register_unstructure_hook(
        Doc,
        make_dict_unstructure_fn(Doc, converter, label=override(omit_if_default=False)),
    )
    record = converter.structure({"lang": "fr"}, Doc)
    assert converter.unstructure(record) == {"lang": "fr", "label": "fr-name"}


@pytest.mark.parametrize("detailed_validation", [True, False])
def test_provenance_works_with_both_validation_modes(detailed_validation):
    receipt_cls, calls = _make_receipt(calls=[])
    converter = cattrs.Converter(
        omit_if_default=True, detailed_validation=detailed_validation
    )

    derived = converter.structure({"lang": "fr"}, receipt_cls)
    explicit = converter.structure({"lang": "fr", "label": "fr-name"}, receipt_cls)
    assert converter.unstructure(derived) == {"lang": "fr"}
    assert converter.unstructure(explicit) == {"lang": "fr", "label": "fr-name"}
    assert calls == ["fr"]


def test_frozen_equal_records_keep_separate_sources():
    calls: list[str] = []

    @attrs.frozen
    class Receipt:
        lang: str = "en"
        label: str = attrs.Factory(
            lambda self: (calls.append(self.lang), f"{self.lang}-name")[1],
            takes_self=True,
        )

    converter = cattrs.Converter(omit_if_default=True)
    derived = converter.structure({"lang": "fr"}, Receipt)
    explicit = converter.structure({"lang": "fr", "label": "fr-name"}, Receipt)

    assert derived == explicit
    assert converter.unstructure(derived) == {"lang": "fr"}
    assert converter.unstructure(explicit) == {"lang": "fr", "label": "fr-name"}


def test_provenance_source_tracking_is_shared_across_converters():
    receipt_cls, calls = _make_receipt()

    structured = cattrs.Converter().structure({"lang": "fr"}, receipt_cls)
    calls.clear()
    sparse = cattrs.Converter(omit_if_default=True)

    assert sparse.unstructure(structured) == {"lang": "fr"}
    assert calls == []


def test_in_memory_concise_payload_replays_export_time_value():
    translations = {"fr": "fr-name"}

    @attrs.define
    class Receipt:
        lang: str = "en"
        label: str = attrs.Factory(
            lambda self: translations[self.lang], takes_self=True
        )

    converter = cattrs.Converter(omit_if_default=True)
    first_payload = converter.unstructure(converter.structure({"lang": "fr"}, Receipt))
    assert first_payload == {"lang": "fr"}
    assert provenance_report(first_payload).entries[0].value == "fr-name"

    translations["fr"] = "fr-new"
    assert converter.structure(first_payload, Receipt).label == "fr-name"


def test_durable_wire_format_replays_after_mapping_update_with_source():
    translations = {"fr": "fr-name"}

    @attrs.define
    class Receipt:
        lang: str = "en"
        label: str = attrs.Factory(
            lambda self: translations[self.lang], takes_self=True
        )
        count: int = 0

    converter = cattrs.Converter(omit_if_default=True)
    first = converter.structure({"lang": "fr"}, Receipt)
    second = converter.structure({"lang": "fr", "label": "fr-name"}, Receipt)

    first_payload = converter.unstructure(first)
    second_payload = converter.unstructure(second)
    assert first_payload == {"lang": "fr"}
    assert second_payload == {"lang": "fr", "label": "fr-name"}

    # The reconciliation export is a serialized document; embed the report
    # in the reserved wire envelope and round-trip through JSON.
    wire = provenance_wire(first_payload)
    assert wire["lang"] == "fr"
    entry = wire[PROVENANCE_KEY]["entries"][0]
    assert entry["field"] == "label"
    assert entry["key"] == "label"
    assert entry["value"] == "fr-name"
    assert "context factory" in entry["source"]
    assert entry["context"]["lang"] == "fr"

    explanation = provenance_explain(wire)
    assert len(explanation) == 1
    assert "label" in explanation[0] and "fr-name" in explanation[0]

    exported = json.loads(json.dumps(wire))

    # The target language mapping is updated for the current version.
    translations["fr"] = "fr-new"
    third = converter.structure({"lang": "fr"}, Receipt)
    assert third.label == "fr-new"

    # The first document still restores the value captured at its export time
    # and its source is explainable from the envelope.
    replayed = converter.structure(exported, Receipt)
    assert (replayed.lang, replayed.label, replayed.count) == ("fr", "fr-name", 0)
    assert converter.unstructure(replayed) == {"lang": "fr"}
    replayed_wire = provenance_wire(converter.unstructure(replayed))
    assert replayed_wire[PROVENANCE_KEY]["entries"][0]["value"] == "fr-name"

    # The second document's explicit declaration survives the same mapping
    # update and is always emitted with its literal value.
    assert converter.structure(second_payload, Receipt).label == "fr-name"
    assert converter.unstructure(
        converter.structure({"lang": "fr", "label": "fr-name"}, Receipt)
    ) == {"lang": "fr", "label": "fr-name"}


def test_plain_dict_with_wire_envelope_is_consumed_without_helper():
    @attrs.define
    class Receipt:
        lang: str = "en"
        label: str = attrs.Factory(lambda self: f"{self.lang}-name", takes_self=True)

    converter = cattrs.Converter(omit_if_default=True)
    wire = {
        "lang": "fr",
        PROVENANCE_KEY: {
            "format": "cattrs-provenance/1",
            "entries": [
                {
                    "field": "label",
                    "key": "label",
                    "value": "fr-name",
                    "source": "test fixture",
                    "context": {"lang": "fr"},
                }
            ],
        },
    }
    record = converter.structure(wire, Receipt)
    assert record.label == "fr-name"
    # The reserved marker is not treated as a business field.
    assert converter.unstructure(record) == {"lang": "fr"}


def test_provenance_report_is_none_for_plain_payloads():
    assert provenance_report({"lang": "fr"}) is None
    assert provenance_explain({"lang": "fr"}) == []
    assert provenance_wire({"lang": "fr"}) == {"lang": "fr"}


def test_multiple_contextual_fields_are_each_omitted_and_replayed():
    @attrs.define
    class MultiTitle:
        lang: str = "en"
        title: str = attrs.Factory(lambda self: f"{self.lang}-title", takes_self=True)
        subtitle: str = attrs.Factory(lambda self: f"{self.title}-sub", takes_self=True)

    converter = cattrs.Converter(omit_if_default=True)
    record = converter.structure({"lang": "fr"}, MultiTitle)
    payload = converter.unstructure(record)

    assert payload == {"lang": "fr"}
    report = provenance_report(payload)
    assert [entry.field for entry in report.entries] == ["title", "subtitle"]

    rebuilt = converter.structure(payload, MultiTitle)
    assert (rebuilt.title, rebuilt.subtitle) == ("fr-title", "fr-title-sub")

    explicit = converter.structure(
        {"lang": "fr", "title": "fr-title", "subtitle": "fr-title-sub"}, MultiTitle
    )
    assert converter.unstructure(explicit) == {
        "lang": "fr",
        "title": "fr-title",
        "subtitle": "fr-title-sub",
    }


def test_custom_unstructure_hook_keeps_its_call_convention():
    hook_calls: list[str] = []

    @attrs.define
    class CustomLabel:
        lang: str = "en"
        label: str = attrs.Factory(lambda self: f"{self.lang}-name", takes_self=True)

    converter = cattrs.Converter(omit_if_default=True)
    converter.register_unstructure_hook(
        CustomLabel,
        make_dict_unstructure_fn(
            CustomLabel,
            converter,
            label=override(
                unstruct_hook=lambda value: (hook_calls.append(value), value.upper())[1]
            ),
        ),
    )
    converter.register_structure_hook(
        CustomLabel, make_dict_structure_fn(CustomLabel, converter)
    )

    derived = converter.structure({"lang": "fr"}, CustomLabel)
    assert converter.unstructure(derived) == {"lang": "fr"}
    assert hook_calls == []  # the omitted field's custom output hook is not run

    explicit = converter.structure({"lang": "fr", "label": "fr-name"}, CustomLabel)
    assert converter.unstructure(explicit) == {"lang": "fr", "label": "FR-NAME"}
    assert hook_calls == ["fr-name"]


def test_inherited_contextual_default_follows_record_context():
    @attrs.define
    class BaseRecord:
        lang: str = "en"
        label: str = attrs.Factory(lambda self: f"{self.lang}-name", takes_self=True)

    @attrs.define
    class ChildRecord(BaseRecord):
        extra: int = 0

    converter = cattrs.Converter(omit_if_default=True)
    record = converter.structure({"lang": "fr", "extra": 3}, ChildRecord)
    assert converter.unstructure(record) == {"lang": "fr", "extra": 3}
    assert converter.structure({"lang": "fr"}, ChildRecord).label == "fr-name"
