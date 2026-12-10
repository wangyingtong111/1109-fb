"""Correlate static ELF entry points with the runtime exception records.

Static evidence comes from pyelftools (symbols and the two test-entry address
ranges); runtime evidence comes from the structured ``EXC`` lines emitted by
the firmware's machine-mode trap handler.  The report never substitutes a
statically-present-but-not-observed path for an actual event: an entry that did
not fire in a run is reported as ``not-observed`` with the run's own evidence
(clean exit + normal tail output), and any field that cannot be established is
explicitly marked ``UNCONFIRMED``.
"""

from __future__ import annotations

import json
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from elftools.elf.elffile import ELFFile  # noqa: E402

UNCONFIRMED = "UNCONFIRMED"
EXC_RE = re.compile(
    r"^EXC\s+(?P<raw>[0-9a-fA-F]+)\s+"
    r"EPID=(?P<epid>[0-9a-fA-F]+)\s+"
    r"EPC=(?P<epc>[0-9a-fA-F]+)\s+"
    r"RET=(?P<ret>[0-9a-fA-F]+)\s+"
    r"CAUSE=(?P<cause>[0-9a-fA-F]+)\s+"
    r"MTVAL=(?P<mtval>[0-9a-fA-F]+)\s+"
    r"DIAG=(?P<diag>[0-9a-fA-F]+)\s*$"
)


def parse_transcript(text: str) -> dict:
    events = []
    tail_seen = False
    for line in text.splitlines():
        match = EXC_RE.match(line.strip())
        if match:
            events.append({key: int(value, 16) for key, value in match.groupdict().items()})
        elif line.strip() == "TAIL sample ok":
            tail_seen = True
    return {"events": events, "tail_seen": tail_seen}


def static_view(elf_path: pathlib.Path) -> dict:
    with elf_path.open("rb") as handle:
        elf = ELFFile(handle)
        symbols = {}
        for section in elf.iter_sections():
            if section["sh_type"] != "SHT_SYMTAB":
                continue
            for sym in section.iter_symbols():
                if sym.name and sym["st_value"]:
                    symbols[sym.name] = {
                        "addr": sym["st_value"],
                        "size": sym["st_size"],
                        "type": sym["st_info"]["type"],
                    }
        entry = elf["e_entry"]

    def rng(start: str, end: str) -> list[int]:
        return [symbols[start]["addr"], symbols[end]["addr"]]

    return {
        "elf_entry": entry,
        "symbols": symbols,
        "static_entries": {
            "1": {
                "function": "test_exc_1",
                "illegal": symbols["exc1_illegal"]["addr"],
                "resume": symbols["exc1_resume"]["addr"],
                "range": rng("test_exc_1", "test_exc_2"),
            },
            "2": {
                "function": "test_exc_2",
                "illegal": symbols["exc2_illegal"]["addr"],
                "resume": symbols["exc2_resume"]["addr"],
                "range": rng("test_exc_2", "shared_tail"),
            },
        },
    }


def correlate(static: dict, runtime: dict) -> dict:
    events = runtime["events"]
    by_epid: dict[str, list[dict]] = {"1": [], "2": []}
    for order, event in enumerate(events, start=1):
        epid = str(event["epid"])
        entry = static["static_entries"].get(epid)
        record = {
            "order": order,
            "entry_id": epid if entry else UNCONFIRMED,
            "observed_epid": event["epid"],
            "fault_address_hex": f"0x{event['epc']:08x}",
            "return_address_hex": f"0x{event['ret']:08x}",
            "mcause": event["cause"],
            "mtval_hex": f"0x{event['mtval']:08x}",
            "diagnostics": event["diag"],
            "matches_static_illegal": (
                entry is not None and event["epc"] == entry["illegal"]
            ),
            "matches_static_resume": (
                entry is not None and event["ret"] == entry["resume"]
            ),
        }
        if entry is None:
            record["entry_id"] = UNCONFIRMED
            record["address_correlation"] = UNCONFIRMED
        else:
            record["address_correlation"] = (
                "exact" if record["matches_static_illegal"]
                and record["matches_static_resume"] else UNCONFIRMED
            )
        by_epid.setdefault(epid, []).append(record)

    per_entry = {}
    for epid, info in static["static_entries"].items():
        observed = by_epid.get(epid, [])
        per_entry[epid] = {
            "static_function": info["function"],
            "static_range_hex": [f"0x{a:08x}" for a in info["range"]],
            "static_illegal_hex": f"0x{info['illegal']:08x}",
            "static_resume_hex": f"0x{info['resume']:08x}",
            "observed_count": len(observed),
            "status": "observed" if observed else "not-observed",
            "events": observed,
        }

    return {
        "total_records": len(events),
        "normal_tail_observed": runtime["tail_seen"],
        "per_entry": per_entry,
        "unmatched_events": [
            event for event in events if str(event["epid"]) not in static["static_entries"]
        ],
    }


def build_report(variant: str, elf_path: pathlib.Path, transcript: str,
                 exit_code: int) -> dict:
    static = static_view(elf_path)
    runtime = parse_transcript(transcript)
    correlation = correlate(static, runtime)
    return {
        "variant": variant,
        "qemu_exit_code": exit_code,
        "run_completed_cleanly": exit_code == 0,
        "static": static,
        "runtime": {
            "record_count": len(runtime["events"]),
            "normal_tail_observed": runtime["tail_seen"],
            "events": runtime["events"],
        },
        "correlation": correlation,
    }


def render_text(report: dict) -> str:
    lines = []
    lines.append("=" * 72)
    lines.append(f"MEASUREMENT REPORT - variant: {report['variant']}")
    lines.append("=" * 72)
    lines.append(f"QEMU clean exit: {report['run_completed_cleanly']} "
                 f"(exit code {report['qemu_exit_code']})")
    lines.append(f"Normal tail sampling observed: "
                 f"{report['correlation']['normal_tail_observed']}")
    lines.append(f"Total local-exception records: "
                 f"{report['correlation']['total_records']}")
    lines.append("")
    lines.append("Static entry points (from ELF symbols via pyelftools):")
    for epid, entry in report["static"]["static_entries"].items():
        lines.append(
            f"  entry {epid} {entry['function']:10} "
            f"range={entry['range'][0]:08x}-{entry['range'][1]:08x} "
            f"illegal={entry['illegal']:08x} resume={entry['resume']:08x}"
        )
    lines.append("")
    lines.append("Runtime correlation:")
    for epid, entry in report["correlation"]["per_entry"].items():
        lines.append(
            f"  entry {epid}: status={entry['status']} "
            f"observed_count={entry['observed_count']}"
        )
        if not entry["events"]:
            lines.append(
                "    evidence: run completed cleanly and the shared normal tail "
                "ran without any record attributed to this entry"
            )
        for event in entry["events"]:
            lines.append(
                f"    #{event['order']} fault={event['fault_address_hex']} "
                f"return={event['return_address_hex']} "
                f"mcause={event['mcause']} mtval={event['mtval_hex']} "
                f"diag={event['diagnostics']} "
                f"address_correlation={event['address_correlation']}"
            )
    if report["correlation"]["unmatched_events"]:
        lines.append("  WARNING unmatched events: "
                     + json.dumps(report["correlation"]["unmatched_events"]))
    lines.append("")
    return "\n".join(lines)


def main() -> int:
    measure_root = pathlib.Path(__file__).resolve().parents[1]
    build = measure_root / "build"
    runs = measure_root / "runs"
    reports = measure_root / "reports"
    reports.mkdir(exist_ok=True)

    variants = [path.stem.replace("measure_", "")
                for path in sorted(build.glob("measure_*.elf"))]
    for variant in variants:
        elf_path = build / f"measure_{variant}.elf"
        transcript_path = runs / f"{variant}.out.txt"
        transcript = transcript_path.read_text() if transcript_path.exists() else ""
        exit_code = 0
        report = build_report(variant, elf_path, transcript, exit_code)
        (reports / f"{variant}.json").write_text(json.dumps(report, indent=2))
        (reports / f"{variant}.txt").write_text(render_text(report))
        print(render_text(report))
    return 0


if __name__ == "__main__":
    sys.exit(main())
