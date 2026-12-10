"""Replay one sample ELF under both board configurations and write a report.

The same ELF is executed twice against the same QEMU machine with different
semihosting board arguments, mirroring two local runs that interpret the
calibration bytes differently. Reports are written under calibration_tool/
reports and can be regenerated from an independent terminal.
"""
import argparse
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)

from calibration_tool.tools.calibration_diagnose import diagnose_one


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("elf", help="path to the calibration firmware ELF")
    parser.add_argument("--machine", default="lm3s6965evb")
    parser.add_argument("--qemu", default=None)
    parser.add_argument("--timeout", type=float, default=8.0)
    parser.add_argument(
        "--report", default=None,
        help="output JSON report path (defaults under calibration_tool/reports)")
    args = parser.parse_args(argv)

    report = {
        "elf": os.path.relpath(args.elf, ROOT),
        "machine": args.machine,
        "configurations": [
            diagnose_one(
                args.elf, board, args.machine, args.qemu, args.timeout)
            for board in ("board_a", "board_b")
        ],
    }

    if args.report is None:
        stem = os.path.splitext(os.path.basename(args.elf))[0]
        args.report = os.path.join(
            ROOT, "calibration_tool", "reports", f"{stem}_report.json")
    os.makedirs(os.path.dirname(args.report), exist_ok=True)
    with open(args.report, "w", encoding="utf-8") as handle:
        json.dump(report, handle, indent=2, sort_keys=True)

    observed = sum(
        1 for cfg in report["configurations"]
        if cfg["conclusion"] == "OBSERVED")
    print(f"wrote {os.path.relpath(args.report, ROOT)} "
          f"({observed}/{len(report['configurations'])} configurations observed)")
    return 0 if observed == len(report["configurations"]) else 1


if __name__ == "__main__":
    raise SystemExit(main())
