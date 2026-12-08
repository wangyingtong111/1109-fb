"""Small dependency-free VCD reader used to compare generated waveforms."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class VcdSnapshot:
    time_ns: int
    values: dict[str, int]


class VcdTrace:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.name_to_id: dict[str, str] = {}
        self.id_to_name: dict[str, str] = {}
        self.widths: dict[str, int] = {}
        self.snapshots: list[VcdSnapshot] = []
        self.timescale_ns = 1.0
        self._parse()

    def time_to_ns(self, raw_time: int) -> float:
        return raw_time * self.timescale_ns

    def _parse(self) -> None:
        text = self.path.read_text(encoding="utf-8", errors="replace")
        lines = text.splitlines()
        timescale_match = re.search(
            r"\$timescale\s+(\d+)\s*(s|ms|us|ns|ps)\s*\$end",
            text,
            re.IGNORECASE | re.DOTALL,
        )
        if timescale_match:
            magnitude = int(timescale_match.group(1))
            unit = timescale_match.group(2).lower()
            unit_to_ns = {"s": 1_000_000_000.0, "ms": 1_000_000.0,
                          "us": 1_000.0, "ns": 1.0, "ps": 0.001}
            self.timescale_ns = magnitude * unit_to_ns[unit]

        end_definitions = None
        var_re = re.compile(
            r"^\$var\s+\S+\s+(\d+)\s+(\S+)\s+(\S+)"
            r"(?:\s*\[[0-9]+:[0-9]+\])?\s+\$end\s*$",
            re.IGNORECASE,
        )

        for index, line in enumerate(lines):
            stripped = line.strip()
            if stripped.startswith("$enddefinitions"):
                end_definitions = index
                break
            match = var_re.match(stripped)
            if match:
                width_text, vid, raw_name = match.groups()
                base_name = raw_name.split("[", 1)[0]
                self.name_to_id[base_name] = vid
                self.id_to_name[vid] = base_name
                self.widths[vid] = int(width_text)

        if end_definitions is None:
            raise ValueError(f"Malformed VCD (no $enddefinitions): {self.path}")

        values: dict[str, int] = {}
        current_time = 0
        snapshot_time: int | None = None

        def take_snapshot(time_ns: int) -> None:
            self.snapshots.append(VcdSnapshot(time_ns, dict(values)))

        for raw_line in lines[end_definitions + 1 :]:
            line = raw_line.strip()
            if not line:
                continue

            if line.startswith("#"):
                if snapshot_time is not None:
                    take_snapshot(snapshot_time)
                current_time = int(line[1:])
                snapshot_time = current_time
                continue

            if line.startswith(("b", "B")):
                parts = line.split()
                if len(parts) >= 2:
                    bit_text = parts[0][1:]
                    vid = parts[1]
                    values[vid] = parse_vcd_bits(bit_text)
                continue

            # Scalar change has the value character immediately before the ID,
            # for example ``0!`` or ``x"``.
            if len(line) >= 2 and line[0] in "01xXzZ":
                values[line[1:]] = parse_vcd_scalar(line[0])

        if snapshot_time is not None:
            take_snapshot(snapshot_time)

    def signal_value(self, snapshot: VcdSnapshot, name: str) -> int | None:
        vid = self.name_to_id.get(name)
        if vid is None:
            return None
        return snapshot.values.get(vid)

    def clock_rising_snapshots(self, clock_name: str = "clk"
                                 ) -> list[VcdSnapshot]:
        rising: list[VcdSnapshot] = []
        previous = 0
        for snapshot in self.snapshots:
            current = self.signal_value(snapshot, clock_name)
            if current is None:
                continue
            if previous == 0 and current == 1:
                rising.append(snapshot)
            previous = current
        return rising

    def active_command_snapshots(self, reset_name: str = "reset"
                                 ) -> list[VcdSnapshot]:
        return [
            snapshot
            for snapshot in self.clock_rising_snapshots()
            if self.signal_value(snapshot, reset_name) == 0
        ]


def parse_vcd_bits(bit_text: str) -> int:
    if any(char in "xXzZ" for char in bit_text):
        masked = "".join("0" if char in "xXzZ" else char for char in bit_text)
        return int(masked, 2)
    return int(bit_text, 2)


def parse_vcd_scalar(value: str) -> int:
    if value in ("1",):
        return 1
    return 0
