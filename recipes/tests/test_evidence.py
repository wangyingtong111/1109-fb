"""Offline unit tests for Alectryon's witness evidence records."""

from __future__ import annotations

from alectryon import core
from alectryon.evidence import (
    EvidenceReport,
    attach_historical_reports,
    build_report,
    parse_coq_value,
    query_witness,
)


GOOD_SOURCE = """\
Lemma witness_has_even : exists n, witness = Some n.
Proof.
  exact I.
Qed.

(* alectryon-evidence: id=witness_value proof=witness_has_even witness=witness *)
Compute witness.
"""


def good_fragments():
    return [[
        core.Sentence("Lemma witness_has_even : exists n, witness = Some n.", [], []),
        core.Text("\n"),
        core.Sentence("Proof.", [], []),
        core.Text("\n  "),
        core.Sentence("exact I.", [], []),
        core.Text("\n"),
        core.Sentence("Qed.", [], []),
        core.Text("\n\n(* alectryon-evidence: id=witness_value "
                  "proof=witness_has_even witness=witness *)\n"),
        core.Sentence("Compute witness.",
                      [core.Message("     = Some 4\n     : option nat")], []),
        core.Text("\n"),
    ]]


def test_coq_value_parser_handles_lists_and_options():
    assert parse_coq_value("4") == (4, True, None)
    assert parse_coq_value("[4; 6; 12]") == ([4, 6, 12], True, None)
    assert parse_coq_value("Some 4") == ({"constructor": "Some", "value": 4}, True, None)
    assert parse_coq_value('"same text"') == ("same text", True, None)


def test_confirmed_report_binds_value_to_closed_proof_and_run():
    report = build_report(
        GOOD_SOURCE, good_fragments(), source_path="lesson.v",
        driver_name="sertop", run_id="current-run",
        created_at="2026-12-09T00:00:00+00:00",
        max_list_items=64, max_output_chars=12000)

    assert report["status"] == "ok"
    assert report["confirmed_witnesses"]["witness_value"]["value"] == {
        "constructor": "Some", "value": 4}
    item = report["evidence_items"][0]
    assert item["confirmed"] is True
    assert item["proof"]["status"] == "closed"
    assert item["provenance"]["run_id"] == "current-run"
    assert EvidenceReport(report).get("witness_value") == {
        "constructor": "Some", "value": 4}


def test_historical_run_is_not_promoted_to_current_report():
    current = build_report(
        GOOD_SOURCE, good_fragments(), run_id="current-run",
        max_list_items=64, max_output_chars=12000)
    old = build_report(
        GOOD_SOURCE, good_fragments(), run_id="old-run",
        created_at="2026-12-08T00:00:00+00:00",
        max_list_items=64, max_output_chars=12000)
    attach_historical_reports(current, [old])

    assert query_witness(current, "witness_value")[0]["run_id"] == "current-run"
    assert query_witness(current, "witness_value", run_id="old-run") == []
    historical = query_witness(
        current, "witness_value", run_id="old-run", include_historical=True)
    assert len(historical) == 1
    assert historical[0]["origin"] == "historical_run"
    assert historical[0]["value"] == {"constructor": "Some", "value": 4}
    assert all(witness["run_id"] == "current-run"
               for witness in current["confirmed_witnesses"].values())


def test_truncated_list_records_missing_tail():
    source = "(* alectryon-evidence: id=long_list proof=P *)\nCompute w.\n"
    fragments = [[
        core.Text("Lemma P : True.\nProof.\nexact I.\nQed.\n\n"),
        core.Sentence("Lemma P : True.", [], []),
        core.Text("\n"),
        core.Sentence("Proof.", [], []),
        core.Text("\n"),
        core.Sentence("exact I.", [], []),
        core.Text("\n"),
        core.Sentence("Qed.", [], []),
        core.Text("\n\n(* alectryon-evidence: id=long_list proof=P *)\n"),
        core.Sentence("Compute w.",
                      [core.Message("     = [1; 2; 3; 4; 5]\n     : list nat")], []),
    ]]
    report = build_report(source, fragments, run_id="trunc-run",
                          max_list_items=2, max_output_chars=None)
    item = report["evidence_items"][0]
    assert item["confirmed"] is True
    assert item["evidence_state"] == "truncated"
    assert item["value"] == [1, 2]
    assert item["truncation"][0]["total_items"] == 5
    assert item["truncation"][0]["omitted_items"] == 3
    assert report["truncation_summary"]["missing_evidence"][0]["status"] == "confirmed"


BARE_SOURCE = """\
Definition candidates : list nat := [1; 3; 4].
Definition witness : option nat := Some 4.

Lemma witness_has_even :
  exists n, witness = Some n /\\ In n candidates.
Proof.
  exists 4.
  repeat split; simpl; intuition.
Qed.

Compute match witness with Some n => n | None => 0 end.
"""


def bare_fragments():
    return [[
        core.Sentence("Definition candidates : list nat := [1; 3; 4].", [], []),
        core.Text("\n"),
        core.Sentence("Definition witness : option nat := Some 4.", [], []),
        core.Text("\n\n"),
        core.Sentence(
            "Lemma witness_has_even :\n"
            "  exists n, witness = Some n /\\ In n candidates.", [], []),
        core.Text("\n"),
        core.Sentence("Proof.", [], []),
        core.Text("\n  "),
        core.Sentence("exists 4.", [], []),
        core.Text("\n  "),
        core.Sentence("repeat split; simpl; intuition.", [], []),
        core.Text("\n"),
        core.Sentence("Qed.", [], []),
        core.Text("\n\n"),
        core.Sentence(
            "Compute match witness with Some n => n | None => 0 end.",
            [core.Message("     = 4\n     : nat")], []),
        core.Text("\n"),
    ]]


def test_auto_discovery_links_bare_compute_to_closed_proof():
    report = build_report(
        BARE_SOURCE, bare_fragments(), source_path="bare.v",
        run_id="auto-run", max_list_items=64, max_output_chars=12000)
    auto_items = [item for item in report["evidence_items"] if item.get("automatic")]
    assert len(auto_items) == 1
    item = auto_items[0]
    assert item["confirmed"] is True
    assert item["witness"] == "witness"
    assert item["proof_id"] == "witness_has_even"
    assert item["proof"]["status"] == "closed"
    assert item["value"] == 4
    assert report["confirmed_witnesses"][item["id"]]["run_id"] == "auto-run"


ADMITTED_ONLY_SOURCE = """\
Definition w : option nat := Some 4.
Lemma pending_proof : exists n, w = Some n.
Proof. exists 4. Admitted.
Compute w.
"""


def admitted_only_fragments():
    return [[
        core.Sentence("Definition w : option nat := Some 4.", [], []),
        core.Text("\n"),
        core.Sentence("Lemma pending_proof : exists n, w = Some n.", [], []),
        core.Text("\n"),
        core.Sentence("Proof.", [], []),
        core.Text("\n"),
        core.Sentence("exists 4.", [], []),
        core.Text("\n"),
        core.Sentence("Admitted.", [], []),
        core.Text("\n"),
        core.Sentence("Compute w.",
                      [core.Message("     = Some 4\n     : option nat")], []),
        core.Text("\n"),
    ]]


def test_auto_discovery_withholds_when_no_closed_proof():
    report = build_report(
        ADMITTED_ONLY_SOURCE, admitted_only_fragments(), source_path="admitted.v",
        run_id="admit-run")
    assert report["proofs"][0]["status"] == "admitted"
    auto_items = [item for item in report["evidence_items"] if item.get("automatic")]
    assert len(auto_items) == 1
    item = auto_items[0]
    assert item["confirmed"] is False
    assert item["confirmation_status"] == "proof_not_linked"
    assert item["output_captured"] is True
    assert item["value"] == {"constructor": "Some", "value": 4}
    assert report["confirmed_witnesses"] == {}


def test_auto_discovery_can_be_disabled():
    report = build_report(
        BARE_SOURCE, bare_fragments(), source_path="bare.v",
        run_id="auto-run", auto_discover=False)
    assert report["evidence_items"] == []
    assert report["confirmed_witnesses"] == {}
    assert report["run"]["options"]["auto_discover"] is False
