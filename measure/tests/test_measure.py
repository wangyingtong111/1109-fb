"""End-to-end and unit tests for the RV32 exception measurement toolchain."""

from __future__ import annotations

import json
import pathlib
import struct
import sys

import pytest

MEASURE = pathlib.Path(__file__).resolve().parents[1]
REPO = MEASURE.parents[0]
sys.path.insert(0, str(MEASURE / "tools"))
sys.path.insert(0, str(REPO))

from rv32asm import assemble, to_bytes  # noqa: E402
from report import UNCONFIRMED, parse_transcript, correlate  # noqa: E402


def test_assembler_basic_encoding():
    program = assemble(["addi t0, zero, 5", "jalr zero, 0(ra)"], 0x80000000)
    assert program.words[0] == (5 << 20) | (0 << 15) | (0 << 12) | (5 << 7) | 0x13
    assert program.words[1] == 0x00008067


def test_assembler_lui_and_li_expansion():
    program = assemble(["li t1, 0x10000000"], 0x80000000)
    assert len(program.words) == 2
    assert program.words[0] & 0xFFFFF000 == 0x10000000


def test_assembler_branch_and_labels():
    program = assemble(["beq t0, zero, target", "nop", "target:", "nop"], 0x80000000)
    # Branch from PC 0 to label at PC 8 -> offset 8.
    word = program.words[0]
    assert word & 0x7F == 0x63               # branch opcode
    assert (word >> 12) & 0x7 == 0           # funct3 = beq
    assert (word >> 15) & 0x1F == 5          # rs1 = t0 (x5)
    assert (word >> 20) & 0x1F == 0          # rs2 = zero (x0)
    b12 = (word >> 31) & 1
    b11 = (word >> 7) & 1
    b10_5 = (word >> 25) & 0x3F
    b4_1 = (word >> 8) & 0xF
    offset = (b12 << 12) | (b11 << 11) | (b10_5 << 5) | (b4_1 << 1)
    assert offset == 8


def test_assembler_rodata_string():
    source = [".section .rodata", "msg:", '.asciz "HI\\n"']
    program = assemble(source, 0x80000000, rodata_base=0x80004000)
    assert program.rodata_labels["msg"] == 0x80004000
    assert bytes(program.rodata) == b"HI\n\x00"


def test_built_firmware_artifacts_present():
    build = MEASURE / "build"
    for variant in ("none", "entry1_diag", "both_diag"):
        assert (build / f"measure_{variant}.elf").exists()
        assert (build / f"measure_{variant}.bin").exists()
        assert (build / f"measure_{variant}.map.json").exists()


def test_elf_parses_with_pyelftools_and_has_entries():
    from elftools.elf.elffile import ELFFile

    elf_path = MEASURE / "build" / "measure_both_diag.elf"
    with elf_path.open("rb") as handle:
        elf = ELFFile(handle)
        assert elf["e_machine"] == "EM_RISCV"
        names = {sym.name for sec in elf.iter_sections()
                 if sec["sh_type"] == "SHT_SYMTAB" for sym in sec.iter_symbols()}
    for required in ("test_exc_1", "test_exc_2", "exc1_illegal",
                     "exc2_resume", "trap_entry", "shared_tail"):
        assert required in names


def test_transcript_parser_counts_records():
    text = (
        "EXC 00000001 EPID=00000001 EPC=800000a8 RET=800000ac "
        "CAUSE=00000002 MTVAL=00000000 DIAG=1\n"
        "TAIL sample ok\n"
    )
    parsed = parse_transcript(text)
    assert parsed["tail_seen"] is True
    assert len(parsed["events"]) == 1
    event = parsed["events"][0]
    assert event["epid"] == 1 and event["cause"] == 2 and event["diag"] == 1


def _static_stub():
    return {
        "static_entries": {
            "1": {"function": "test_exc_1", "illegal": 0x800000A8,
                  "resume": 0x800000AC, "range": [0, 1]},
            "2": {"function": "test_exc_2", "illegal": 0x800000D0,
                  "resume": 0x800000D4, "range": [1, 2]},
        }
    }


def test_correlation_zero_events_is_evidence_backed():
    runtime = {"events": [], "tail_seen": True}
    result = correlate(_static_stub(), runtime)
    assert result["total_records"] == 0
    assert result["normal_tail_observed"] is True
    for entry in result["per_entry"].values():
        assert entry["status"] == "not-observed"
        assert entry["observed_count"] == 0


def test_correlation_two_adjacent_entries_keep_separate_identity():
    runtime = {
        "events": [
            {"epid": 1, "epc": 0x800000A8, "ret": 0x800000AC,
             "cause": 2, "mtval": 0, "diag": 1, "raw": 1},
            {"epid": 2, "epc": 0x800000D0, "ret": 0x800000D4,
             "cause": 2, "mtval": 0, "diag": 1, "raw": 2},
        ],
        "tail_seen": True,
    }
    result = correlate(_static_stub(), runtime)
    assert result["total_records"] == 2
    assert result["per_entry"]["1"]["observed_count"] == 1
    assert result["per_entry"]["2"]["observed_count"] == 1
    assert result["per_entry"]["1"]["events"][0]["address_correlation"] == "exact"
    assert result["per_entry"]["2"]["events"][0]["address_correlation"] == "exact"
    assert result["unmatched_events"] == []


def test_unknown_epid_is_unconfirmed_not_guessed():
    runtime = {
        "events": [{"epid": 9, "epc": 0x1, "ret": 0x2,
                    "cause": 2, "mtval": 0, "diag": 1, "raw": 9}],
        "tail_seen": True,
    }
    result = correlate(_static_stub(), runtime)
    assert len(result["unmatched_events"]) == 1


@pytest.mark.parametrize("variant,expected_records", [
    ("none", 0),
    ("entry1", 0),
    ("entry1_diag", 1),
    ("entry2", 0),
    ("entry2_diag", 1),
    ("both_diag", 2),
])
def test_report_files_match_expected_counts(variant, expected_records):
    report = json.loads((MEASURE / "reports" / f"{variant}.json").read_text())
    assert report["correlation"]["total_records"] == expected_records
    assert report["run_completed_cleanly"] is True
    assert report["correlation"]["normal_tail_observed"] is True


def test_record_budget_under_one_mebibyte():
    transcript = (MEASURE / "runs" / "both_diag.out.txt").read_text()
    record_bytes = sum(len(line) + 1 for line in transcript.splitlines()
                       if line.startswith("EXC "))
    assert record_bytes <= 1024 * 1024
