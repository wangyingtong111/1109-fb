#!/usr/bin/env python3
"""End-to-end Python verification for Alectryon Coq witness evidence records.

This is the acceptance harness for the ``alectryon.evidence`` feature.  It runs
real Rocq/Coq through Alectryon's SerAPI driver and checks every guarantee of
the teaching scenario:

* a finite-search witness (first even candidate) and identical-looking
  ``idtac`` debug output are contrasted;
* values read from real ``Compute`` commands match an independent ``coqc``
  recompilation of the same small sample;
* an admitted / incomplete proof leaves ordinary messages visible but produces
  no confirmed witness;
* long lists and raw output are size-limited while truncation metadata still
  proves that computation happened and where evidence ends;
* the default Alectryon JSON path is unchanged when evidence options are off,
  and read-only queries never start Coq;
* an older run's identical value (evidence report or plain Alectryon JSON) is
  kept as historical lineage but cannot be confirmed as the current run;
* directive-free lessons are automatically discovered and linked to the
  completed existential proof; the integrated ``evidence`` backend and the
  ``--evidence-record`` sidecar CLI both emit valid reports.

Run from anywhere with the repository Python (the script bootstraps the
shared GSB dependency tree when present)::

    python recipes/tests/coq_witness_evidence.py

Exit code 0 means every check passed.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))


def bootstrap_runtime() -> Path | None:
    """Make the shared GSB Python deps and local Rocq toolchain discoverable."""
    gsb_root: Path | None = None
    for candidate in (ROOT, *ROOT.parents):
        if (candidate / "deps" / "repl" / "bs4").is_dir() and \
           (candidate / "tools" / "rocq" / "bin" / "sertop.exe").exists():
            gsb_root = candidate
            break

    if gsb_root is not None:
        dep_dirs = [
            gsb_root / "deps" / "python",
            gsb_root / "deps" / "repl",
            gsb_root / "deps" / "extra",
        ]
        for dep in dep_dirs:
            if dep.is_dir() and str(dep) not in sys.path:
                sys.path.append(str(dep))
        existing = os.environ.get("PYTHONPATH", "")
        os.environ["PYTHONPATH"] = os.pathsep.join(
            [str(ROOT), *[str(d) for d in dep_dirs if d.is_dir()], existing]
        ).rstrip(os.pathsep)
        rocq_bin = gsb_root / "tools" / "rocq" / "bin"
        if rocq_bin.is_dir() and str(rocq_bin) not in os.environ.get("PATH", ""):
            os.environ["PATH"] = str(rocq_bin) + os.pathsep + os.environ.get("PATH", "")
        rocq_lib = gsb_root / "tools" / "rocq" / "lib"
        os.environ.setdefault("COQLIB", str(rocq_lib / "coq"))
        os.environ.setdefault("COQCORELIB", str(rocq_lib / "coq-core"))
        os.environ.setdefault("OCAMLPATH", str(rocq_lib))

    os.environ.setdefault("PYTHONUTF8", "1")
    os.environ.setdefault("PYTHONIOENCODING", "utf-8")
    os.environ.setdefault("PYTHONDONTWRITEBYTECODE", "1")
    return gsb_root


bootstrap_runtime()

from alectryon import evidence  # noqa: E402

FIXTURE_DIR = ROOT / "recipes" / "tests" / "coq_witness"
GOOD_SOURCE = FIXTURE_DIR / "printed_computation.v"
BARE_SOURCE = FIXTURE_DIR / "bare_computation.v"
PENDING_SOURCE = FIXTURE_DIR / "pending_computation.v"
SPOOF_SOURCE = FIXTURE_DIR / "spoofed_debug.v"
OLD_RUN_ID = "old-round-printed-computation"


class CheckFailure(AssertionError):
    pass


def check(condition: bool, message: str) -> None:
    if not condition:
        raise CheckFailure(message)
    print(f"CHECK PASS: {message}", flush=True)


def find_coqc() -> str | None:
    evidence.ensure_coq_environment("sertop")
    coqc = shutil.which("coqc") or shutil.which("coqc.exe")
    if coqc:
        return coqc
    sertop = shutil.which("sertop") or shutil.which("sertop.exe")
    if sertop:
        sibling = Path(sertop).parent
        for candidate in ("coqc.exe", "coqc"):
            if (sibling / candidate).exists():
                return str(sibling / candidate)
    return None


def record_source_file(source_path: Path, report_path: Path, **kwargs) -> dict:
    source = source_path.read_text(encoding="utf-8")
    report = evidence.record_source(
        source, source_path=source_path, echo_observer=False, **kwargs)
    evidence.write_json_report(report_path, report)
    return report


def run_cli(*args: str, timeout: int = 180) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-B", "-m", "alectryon", *args],
        cwd=ROOT, capture_output=True, text=True, encoding="utf-8",
        errors="replace", timeout=timeout, env=os.environ.copy())


def parse_coqc_values(stdout: str) -> list:
    values = []
    block_re = re.compile(
        r"^\s*=\s*(?P<value>.*?)\n\s*:\s*(?P<type>[^\n]+?)\s*(?=\n|$)",
        re.MULTILINE | re.DOTALL)
    for match in block_re.finditer(stdout):
        value, parsed, _ = evidence.parse_coq_value(match.group("value"))
        if parsed:
            values.append(value)
    return values


def main() -> int:
    coqc = find_coqc()
    check(coqc is not None, "a real coqc/Rocq compiler is available")
    check(shutil.which("sertop") is not None, "a real sertop/SerAPI driver is available")

    temp_root = Path(os.environ.get(
        "ALECTRYON_EVIDENCE_TMP", ROOT / ".coq-witness-evidence-tmp"))
    temp_root.mkdir(parents=True, exist_ok=True)
    tmp = temp_root / "acceptance-run"
    tmp.mkdir(parents=True, exist_ok=True)

    good_report_path = tmp / "current-evidence.json"
    pending_report_path = tmp / "pending-evidence.json"
    spoof_report_path = tmp / "spoof-evidence.json"
    spoof_strict_path = tmp / "spoof-strict-evidence.json"
    bare_report_path = tmp / "bare-evidence.json"
    bare_strict_path = tmp / "bare-strict-evidence.json"
    incomplete_source = tmp / "incomplete-proof.v"
    incomplete_report_path = tmp / "incomplete-evidence.json"
    old_report_path = tmp / "old-run-evidence.json"
    old_print_path = tmp / "old-run-print.io.json"
    combined_path = tmp / "combined-lineage.json"
    reference_source = tmp / "recompile_reference.v"
    cli_evidence_path = tmp / "cli-evidence.json"
    cli_normal_json = tmp / "cli-normal.io.json"
    cli_default_json = tmp / "cli-default.io.json"
    cli_sidecar_path = tmp / "cli-sidecar.json"
    cli_html_path = tmp / "printed.html"
    cli_html_stderr = tmp / "html.stderr"

    # 1. Completed lesson: five marked computations confirmed with exact values.
    current = record_source_file(
        GOOD_SOURCE, good_report_path,
        max_list_items=8, max_output_chars=250)
    current_report = evidence.EvidenceReport.load(good_report_path)
    current_id = current_report.run_id

    check(current["status"] == "ok",
          f"completed lesson report status is ok ({current['status']}: "
          f"{current.get('truncation_summary', {}).get('missing_evidence')})")
    check(len(current["confirmed_witnesses"]) == 5,
          "five marked computations have confirmed witnesses")
    check(current_report.get("witness_value") == 4, "witness_value reads 4 from current Coq run")
    check(current_report.get("witness_square") == 16, "witness_square reads 16")
    check(current_report.get("even_candidates") == [4, 6, 12],
          "even_candidates reads [4; 6; 12]")
    check(current_report.get("even_count") == 3, "even_count reads 3")
    witness_matches = current_report.query("witness")
    check(len(witness_matches) == 5, "querying by witness name returns all linked values")
    check(all(m["run_id"] == current_id for m in witness_matches),
          "all query results belong to the current run")

    long_item = next(item for item in current["evidence_items"]
                     if item["id"] == "long_witness_series")
    list_truncation = next(t for t in long_item["truncation"]
                           if t["type"] == "list_items")
    char_truncation = next(t for t in long_item["truncation"]
                           if t["type"] == "output_chars")
    check(long_item["confirmed"] and long_item["evidence_state"] == "truncated",
          "long list remains confirmed but explicitly truncated")
    check(long_item["value"] == list(range(4, 12)),
          "truncated structured list retains first eight computed values")
    check(list_truncation["total_items"] == 120
          and list_truncation["visible_items"] == 8
          and list_truncation["omitted_items"] == 112
          and list_truncation["missing_after_index"] == 8,
          "list truncation records total, visible, omitted, and missing index")
    check(char_truncation["total_chars"] > char_truncation["limit"]
          and char_truncation["omitted_chars"] > 0
          and char_truncation["missing_after_char"] == char_truncation["limit"],
          "raw-output truncation records the missing character boundary")
    check(long_item["executed"] and long_item["output_captured"]
          and long_item["proof"]["status"] == "closed",
          "truncated record still proves computation occurred and proof closed it")
    summary = current["truncation_summary"]
    check(summary["truncated"] and summary["evidence_items_truncated"] == 1
          and summary["output_chars_limited"] == 1,
          "report-wide truncation summary identifies the limited item")

    debug_messages = [
        message for message in current["ordinary_messages"]
        if "DEBUG witness=4 square=16" in message["contents"]
    ]
    check(len(debug_messages) == 1 and debug_messages[0]["evidence_id"] is None,
          "identical free-text debug output stays ordinary and is not evidence")

    # 2. Independent recompilation with coqc must agree with the live values.
    reference_source.write_text(GOOD_SOURCE.read_text(encoding="utf-8"), encoding="utf-8")
    compiled = subprocess.run(
        [coqc, "-w", "all", str(reference_source)],
        cwd=tmp, capture_output=True, text=True, encoding="utf-8",
        errors="replace", timeout=180, env=os.environ.copy())
    check(compiled.returncode == 0,
          f"recompiled small Coq sample with coqc (rc={compiled.returncode}; "
          f"{compiled.stderr[-800:]})")
    reference_values = parse_coqc_values(compiled.stdout)
    check(reference_values[:4] == [4, 16, [4, 6, 12], 3],
          f"independent coqc values match expected witness values: {reference_values[:4]}")
    alectryon_values = [current_report.get(key) for key in
                        ("witness_value", "witness_square", "even_candidates", "even_count")]
    check(alectryon_values == reference_values[:4],
          "Alectryon evidence values equal values from recompiled Coq sample")

    # 3. Admitted / unfinished proof: messages survive, no confirmed witness.
    pending = record_source_file(PENDING_SOURCE, pending_report_path)
    pending_report = evidence.EvidenceReport.load(pending_report_path)
    check(pending["confirmed_witnesses"] == {},
          "admitted/unfinished proof produces no confirmed witness result")
    pending_item = pending["evidence_items"][0]
    check(pending_item["confirmation_status"] == "proof_not_closed"
          and pending_item["value"] == 4 and pending_item["output_captured"],
          "pending run may show the computed observation but cannot confirm the witness")
    check(any("DEBUG witness=4 square=16" in message["contents"]
              for message in pending["ordinary_messages"]),
          "ordinary debug message is still collected for the pending proof")
    check(pending["proofs"][0]["status"] == "admitted",
          "linked proof is explicitly recorded as Admitted, not closed")

    incomplete_text = PENDING_SOURCE.read_text(encoding="utf-8").replace(
        "Admitted.", "Qed.", 1)
    incomplete_source.write_text(incomplete_text, encoding="utf-8")
    incomplete = record_source_file(incomplete_source, incomplete_report_path)
    check(incomplete["confirmed_witnesses"] == {},
          "failed Qed/incomplete proof produces no confirmed witness")
    check(any(proof["status"] == "failed" for proof in incomplete["proofs"]),
          "failed incomplete Qed is recorded as a failed proof")
    check(any(item["confirmation_status"] != "confirmed"
              for item in incomplete["evidence_items"]),
          "evidence linked to the failed proof remains unconfirmed")

    # 4. Spoofed idtac envelope: the marker print is rejected; the genuine
    #    trailing Compute is auto-confirmed only because it is a real command.
    spoof = record_source_file(SPOOF_SOURCE, spoof_report_path)
    spoof_report = evidence.EvidenceReport.load(spoof_report_path)
    spoof_item = next(item for item in spoof["evidence_items"]
                      if item["id"] == "spoofed_text")
    check(spoof_item["confirmation_status"] == "rejected_command"
          and spoof_item["source"]["command"].lstrip().startswith("idtac"),
          "directive attached to idtac is rejected because it is not a Compute command")
    check(not spoof_item["confirmed"],
          "the spoofed envelope itself is never a confirmed witness")
    check(any("ALECTRYON_EVIDENCE id=witness_value" in message["contents"]
              for message in spoof["ordinary_messages"]),
          "spoofed printed envelope remains available as an ordinary message")
    auto_confirmed = [item for item in spoof["evidence_items"]
                      if item.get("automatic") and item["confirmed"]]
    check(len(auto_confirmed) == 1 and auto_confirmed[0]["value"] == 4
          and auto_confirmed[0]["proof_id"] == "witness_has_even"
          and auto_confirmed[0]["proof"]["status"] == "closed",
          "the separate genuine Compute in the spoof file is auto-linked and confirmed")
    check(set(spoof["confirmed_witnesses"]) == {auto_confirmed[0]["id"]},
          "only the real current-run computation is confirmed in the spoof case")

    spoof_strict = record_source_file(
        SPOOF_SOURCE, spoof_strict_path, auto_discover=False)
    check(spoof_strict["confirmed_witnesses"] == {}
          and any(item["id"] == "spoofed_text"
                  and item["confirmation_status"] == "rejected_command"
                  for item in spoof_strict["evidence_items"]),
          "directive-only mode never confirms the idtac spoof or the bare Compute")

    # 5. Directive-free lesson: automatic discovery + proof linking.
    bare = record_source_file(
        BARE_SOURCE, bare_report_path,
        max_list_items=8, max_output_chars=250)
    bare_report = evidence.EvidenceReport.load(bare_report_path)
    check(bare["status"] == "ok" and len(bare["confirmed_witnesses"]) == 5,
          "directive-free lesson yields five auto-discovered confirmed values")
    check(all(item.get("automatic") and item["confirmed"]
              and item["proof_id"] == "witness_has_even"
              and item["proof"]["status"] == "closed"
              for item in bare["evidence_items"]),
          "every auto item is linked to the completed existential proof")
    bare_values = [match["value"] for match in bare_report.query("witness")]
    check(len(bare_values) == 5, "querying the auto lesson returns five values")
    for expected in (4, 16, 3, [4, 6, 12], list(range(4, 12))):
        check(expected in bare_values,
              f"auto-discovered value {expected!r} matches the finite-search lesson")
    bare_strict = record_source_file(
        BARE_SOURCE, bare_strict_path, auto_discover=False)
    check(bare_strict["evidence_items"] == []
          and bare_strict["confirmed_witnesses"] == {},
          "disabling auto-discovery leaves only explicit directives as records")

    # 6. Old run isolation: old evidence report + old plain Alectryon JSON.
    old_report = record_source_file(
        GOOD_SOURCE, old_report_path, run_id=OLD_RUN_ID,
        created_at="2026-12-08T10:00:00+00:00",
        max_list_items=64, max_output_chars=12000)
    old_print = run_cli(
        "--coq-driver", "sertop", "--frontend", "coq", "--backend", "json",
        str(GOOD_SOURCE), "-o", str(old_print_path), timeout=180)
    check(old_print.returncode == 0,
          f"default Alectryon JSON path still works without evidence options "
          f"(rc={old_print.returncode}; {old_print.stderr[-400:]})")
    old_print_data = json.loads(old_print_path.read_text(encoding="utf-8"))
    check(isinstance(old_print_data, list)
          and any(fragment.get("_type") == "sentence"
                  for chunk in old_print_data for fragment in chunk),
          "default JSON contains the original Alectryon sentence records")

    combined = json.loads(good_report_path.read_text(encoding="utf-8"))
    evidence.attach_historical_reports(combined, [old_report_path, old_print_path])
    combined_path.write_text(
        json.dumps(combined, ensure_ascii=False, indent=2), encoding="utf-8")
    combined_report = evidence.EvidenceReport(combined)

    current_query = combined_report.query("witness_value")
    check(len(current_query) == 1
          and current_query[0]["run_id"] == current_id
          and current_query[0]["value"] == 4,
          "combined report confirms only the current run's witness value")
    stale_default = combined_report.query("witness_value", run_id=OLD_RUN_ID)
    check(stale_default == [],
          "an old run id is not promoted to the current report")
    historical_query = combined_report.query(
        "witness_value", run_id=OLD_RUN_ID, include_historical=True)
    check(len(historical_query) == 1
          and historical_query[0]["origin"] == "historical_run"
          and historical_query[0]["run_id"] == OLD_RUN_ID
          and historical_query[0]["value"] == 4,
          "old identical value remains queryable only as historical evidence")
    history_kinds = {item["kind"] for item in combined["historical_runs"]}
    check(history_kinds == {"evidence_report", "alectryon_json_print"},
          "old evidence report and old Alectryon print are both isolated as history")
    check(all(witness["run_id"] == current_id
              for witness in combined["confirmed_witnesses"].values()),
          "every confirmed witness in the combined report belongs to this run")

    cli_query = subprocess.run(
        [sys.executable, "-B", "-m", "alectryon.evidence", "query",
         str(combined_path), "--key", "witness_value"],
        cwd=ROOT, capture_output=True, text=True, encoding="utf-8",
        timeout=30, env=os.environ.copy())
    check(cli_query.returncode == 0,
          "read-only evidence query CLI exits successfully")
    cli_matches = json.loads(cli_query.stdout)
    check(len(cli_matches) == 1 and cli_matches[0]["value"] == 4
          and cli_matches[0]["run_id"] == current_id,
          "querying a saved report through the CLI does not rerun Coq and returns current value")

    # 7. Integrated ``evidence`` backend through the main Alectryon CLI.
    cli_ev = run_cli(
        "--coq-driver", "sertop", "--frontend", "coq", "--backend", "evidence",
        "--evidence-max-list-items", "8", "--evidence-max-output-chars", "250",
        str(GOOD_SOURCE), "-o", str(cli_evidence_path), timeout=180)
    check(cli_ev.returncode == 0,
          f"`--backend evidence` CLI succeeds (rc={cli_ev.returncode}; "
          f"{cli_ev.stderr[-800:]})")
    cli_ev_report = json.loads(cli_evidence_path.read_text(encoding="utf-8"))
    check(cli_ev_report["status"] == "ok"
          and len(cli_ev_report["confirmed_witnesses"]) == 5,
          "main CLI evidence backend writes five confirmed witnesses")
    check(cli_ev_report["confirmed_witnesses"]["long_witness_series"]["truncated"]
          is True,
          "CLI evidence backend honors truncation limits")

    # 8. Sidecar on the ordinary JSON backend: main output unchanged.
    cli_side = run_cli(
        "--coq-driver", "sertop", "--frontend", "coq", "--backend", "json",
        "--evidence-max-list-items", "8", "--evidence-max-output-chars", "250",
        str(GOOD_SOURCE), "-o", str(cli_normal_json),
        "--evidence-record", str(cli_sidecar_path), timeout=180)
    check(cli_side.returncode == 0,
          f"`--evidence-record` sidecar on JSON backend succeeds "
          f"(rc={cli_side.returncode}; {cli_side.stderr[-800:]})")
    cli_normal = json.loads(cli_normal_json.read_text(encoding="utf-8"))
    check(isinstance(cli_normal, list)
          and any(f.get("_type") == "sentence" for ch in cli_normal for f in ch)
          and "= 4" in json.dumps(cli_normal, ensure_ascii=False),
          "sidecar run still writes the original Alectryon JSON with Coq results")
    cli_side_report = json.loads(cli_sidecar_path.read_text(encoding="utf-8"))
    check(len(cli_side_report["confirmed_witnesses"]) == 5
          and cli_side_report["status"] == "ok",
          "sidecar report contains the same five confirmed witnesses")
    cli_default = run_cli(
        "--coq-driver", "sertop", "--frontend", "coq", "--backend", "json",
        str(GOOD_SOURCE), "-o", str(cli_default_json), timeout=180)
    check(cli_default.returncode == 0, "plain JSON backend without evidence flags succeeds")
    check(json.loads(cli_default_json.read_text(encoding="utf-8")) == cli_normal,
          "adding --evidence-record does not alter the ordinary JSON output")

    # 9. HTML backend regression (the reviewer-facing document path).
    html_run = run_cli(
        "--coq-driver", "sertop", "--frontend", "coq", "--backend", "webpage",
        str(GOOD_SOURCE), "-o", str(cli_html_path), timeout=180)
    cli_html_stderr.write_text(html_run.stderr, encoding="utf-8")
    check(html_run.returncode == 0 and cli_html_path.exists(),
          f"HTML backend still renders the lesson (rc={html_run.returncode}; "
          f"{html_run.stderr[-400:]})")
    html_text = cli_html_path.read_text(encoding="utf-8", errors="replace")
    check("witness_has_even" in html_text and "alectryon" in html_text,
          "rendered HTML contains the completed witness lemma and Alectryon markup")

    shutil.rmtree(tmp, ignore_errors=True)
    try:
        temp_root.rmdir()
    except OSError:
        pass

    print("\nALL COQ WITNESS EVIDENCE CHECKS PASSED", flush=True)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception:
        traceback.print_exc()
        raise SystemExit(1)
