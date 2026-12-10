"""pyelftools-backed diagnostic entry point for the calibration replay.

For each board configuration this tool:

1. reads the static ELF facts through pyelftools (file byte order, calibration
   section bytes, board-table offsets and endian / half-select words),
2. replays the same ELF under a chosen QEMU machine and captures the bounded
   observation frame,
3. proves the frame actually accessed the expected offset, and
4. reports the marker, the configuration-specific value and the neighbouring
   control bits as separate observations backed by the raw window bytes.

Identical markers never collapse to a first-match record: the board table's
explicit offset is the only key used to select a record. Incomplete or expired
observations produce an explainable status rather than a measurement.
"""
import argparse
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)

from elftools.elf.elffile import ELFFile

from calibration_tool.firmware.calib_model import (
    BOARD_TABLE,
    RECORD_SIZE,
    interpret,
    parse_record,
)
from calibration_tool.tools.frame_codec import FrameError, parse_frame
from calibration_tool.tools.qemu_replay import (
    STATUS_OK,
    replay,
)

BOARD_IDS = {"board_a": "A", "board_b": "B"}


def static_elf_facts(path):
    """Collect the file-level and section-level facts through pyelftools."""
    with open(path, "rb") as handle:
        elf = ELFFile(handle)
        calib = elf.get_section_by_name(".calib")
        boardtab = elf.get_section_by_name(".boardtab")
        if calib is None or boardtab is None:
            raise ValueError("ELF is missing .calib or .boardtab section")
        facts = {
            "elf_class": elf.elfclass,
            "file_little_endian": elf.little_endian,
            "ei_data": elf["e_ident"]["EI_DATA"],
            "machine": elf.header["e_machine"],
            "calib_addr": calib["sh_addr"],
            "calib_size": calib["sh_size"],
            "calib_bytes": calib.data().hex().upper(),
            "boardtab_addr": boardtab["sh_addr"],
            "boardtab_bytes": boardtab.data().hex().upper(),
        }
    return facts


def expected_record(facts, board):
    """Select the expected record by explicit board offset, not marker scan."""
    offset = BOARD_TABLE[board]["record_offset"]
    blob = bytes.fromhex(facts["calib_bytes"])
    end = offset + RECORD_SIZE
    if end > len(blob):
        raise IndexError(f"board {board} offset {offset} exceeds .calib")
    return offset, blob[offset:end]


def diagnose_one(elf_path, board, machine, qemu_path, timeout):
    facts = static_elf_facts(elf_path)
    result = {
        "board": board,
        "machine": machine,
        "static": facts,
    }

    offset, expected_raw = expected_record(facts, board)
    result["static"]["expected_record_offset"] = offset
    result["static"]["expected_record_hex"] = expected_raw.hex().upper()

    capture = replay(
        elf_path, BOARD_IDS[board], machine=machine,
        qemu_path=qemu_path, timeout=timeout)
    result["capture_status"] = capture["status"]
    result["raw_frame_hex"] = capture["raw"].hex().upper()

    if capture["status"] != STATUS_OK:
        result["conclusion"] = "NO_CONCLUSION"
        result["explanation"] = capture.get(
            "detail", f"runtime status {capture['status']}")
        return result

    try:
        frame = parse_frame(capture["raw"])
    except FrameError as exc:
        result["conclusion"] = "NO_CONCLUSION"
        result["explanation"] = f"unusable frame: {exc}"
        return result

    result["frame"] = {
        key: value for key, value in frame.items() if key != "window"}

    # The runtime must prove it touched the exact board-table offset, and the
    # observed window must match the static ELF bytes at that offset.
    offset_match = frame["record_offset"] == offset
    bytes_match = frame["window"] == expected_raw
    result["access_proof"] = {
        "runtime_offset": frame["record_offset"],
        "expected_offset": offset,
        "offset_match": offset_match,
        "bytes_match_static": bytes_match,
    }

    if not (offset_match and bytes_match):
        result["conclusion"] = "NO_CONCLUSION"
        result["explanation"] = (
            "runtime did not observe the board-selected record; refusing to "
            "interpret a value from the wrong location")
        return result

    record = parse_record(frame["window"])
    decoded = interpret(frame["window"], board)
    result["measurement"] = {
        "marker": record["marker"].decode("ascii"),
        "raw_field_hex": f"{record['raw_field']:08X}",
        "field_endian": decoded["field_endian"],
        "field_value_hex": f"{decoded['field_value']:08X}",
        "control_word_hex": f"{record['control_word']:08X}",
        "value_hex": f"{decoded['value']:04X}",
        "control_bits_hex": f"{decoded['control_bits']:04X}",
        "crc_ok": record["crc_ok"],
    }
    result["conclusion"] = "OBSERVED"
    result["explanation"] = (
        "frame observed the board-selected offset with bytes matching the "
        "static ELF; value and control bits are reported separately")
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("elf", help="path to the calibration firmware ELF")
    parser.add_argument(
        "--machine", default="lm3s6965evb",
        help="QEMU machine for both board configurations")
    parser.add_argument("--qemu", default=None, help="qemu-system-arm path")
    parser.add_argument("--timeout", type=float, default=8.0)
    parser.add_argument("--json", action="store_true", help="emit JSON only")
    args = parser.parse_args(argv)

    report = {
        "elf": os.path.relpath(args.elf, ROOT),
        "configurations": [
            diagnose_one(
                args.elf, board, args.machine, args.qemu, args.timeout)
            for board in ("board_a", "board_b")
        ],
    }

    if args.json:
        print(json.dumps(report, indent=2, sort_keys=True))
        return 0

    print_human_report(report)
    return 0


def print_human_report(report):
    first = report["configurations"][0]
    static = first["static"]
    print(f"ELF: {report['elf']}")
    print(
        f"static EI_DATA little_endian={static['file_little_endian']} "
        f"class={static['elf_class']} machine={static['machine']}")
    print(f".calib @ {static['calib_addr']:#x} "
          f"({static['calib_size']} bytes): {static['calib_bytes']}")
    for cfg in report["configurations"]:
        print(f"\n[{cfg['board']} on {cfg['machine']}] status={cfg['capture_status']}")
        if cfg["conclusion"] != "OBSERVED":
            print(f"  no conclusion: {cfg['explanation']}")
            continue
        proof = cfg["access_proof"]
        measure = cfg["measurement"]
        print(f"  accessed offset={proof['runtime_offset']} "
              f"(expected {proof['expected_offset']}, match={proof['offset_match']})")
        print(f"  raw window={cfg['frame']['window_hex']} "
              f"(matches static={proof['bytes_match_static']})")
        print(f"  marker={measure['marker']} "
              f"raw_field={measure['raw_field_hex']} "
              f"endian={measure['field_endian']} "
              f"field_value={measure['field_value_hex']}")
        print(f"  control_word={measure['control_word_hex']} "
              f"value={measure['value_hex']} "
              f"control_bits={measure['control_bits_hex']} "
              f"crc_ok={measure['crc_ok']}")


if __name__ == "__main__":
    raise SystemExit(main())
