"""Tests for the calibration-table identity diagnostics package.

The fixtures are synthetic ELF images built in-process, so the suite has no
toolchain or external-binary dependency.
"""

from __future__ import annotations

import os
import tempfile
import unittest

from calibdiag import MAX_OBSERVATION_POINTS, TOTAL_BUDGET_BYTES
from calibdiag.elfbuild import build_elf
from calibdiag.identity import read_image_identity
from calibdiag.report import build_run_report, serialize_report
from calibdiag.resolve import resolve_run
from calibdiag.static import catalog_candidates
from calibdiag.trace import parse_trace
from elftools.elf.elffile import ELFFile

TABLE_A = [0xABCD, 0x11, 0x12, 0x13, 0x14, 0x15]
TABLE_B = [0xABCD, 0x21, 0x22, 0x23, 0x24, 0x25]


class CalibDiagTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "sample.elf")
        with open(self.path, "wb") as handle:
            handle.write(build_elf(TABLE_A, TABLE_B))
        # A second, larger image for the bounded-window tests.
        big = list(range(200))
        big[0] = 0xABCD
        self.big_path = os.path.join(self.tmp.name, "big.elf")
        with open(self.big_path, "wb") as handle:
            handle.write(build_elf(big, big))

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _candidates(self):
        with open(self.path, "rb") as stream:
            elffile = ELFFile(stream)
            identity = read_image_identity(self.path, elffile)
            candidates = catalog_candidates(elffile, identity.sha256)
        return identity, candidates

    def test_static_catalog_lists_both_tables_with_distinct_identity(self):
        identity, candidates = self._candidates()
        self.assertEqual(len(candidates), 2)
        self.assertNotEqual(candidates[0].table_id, candidates[1].table_id)
        # Same leading check value but distinct objects.
        self.assertEqual(
            candidates[0].check_value, candidates[1].check_value
        )
        self.assertEqual(candidates[0].check_value, 0xABCD)
        # Distinct non-overlapping runtime addresses.
        self.assertNotEqual(candidates[0].vaddr, candidates[1].vaddr)
        for cand in candidates:
            self.assertEqual(cand.evidence, "static")
        self.assertEqual(len(identity.sha256), 64)
        self.assertIsNotNone(identity.build_id)

    def test_shared_check_value_does_not_merge_launch_conditions(self):
        trace_a = f"run-a R 0x{self._addr('a'):x} 0xabcd\n"
        trace_b = f"run-b R 0x{self._addr('b'):x} 0xabcd\n"
        report_a = build_run_report(self.path, "run-a", trace_a)
        report_b = build_run_report(self.path, "run-b", trace_b)
        self.assertNotEqual(
            report_a["used_table_id"], report_b["used_table_id"]
        )
        self.assertEqual(
            report_a["runtime"]["used_table"]["symbol"], "calib_table_a"
        )
        self.assertEqual(
            report_b["runtime"]["used_table"]["symbol"], "calib_table_b"
        )

    def test_runtime_evidence_only_for_accessed_table(self):
        _, candidates = self._candidates()
        trace = parse_trace(f"run-x R 0x{self._addr('b'):x} 0xabcd\n")
        result = resolve_run("run-x", trace, candidates)
        self.assertEqual(len(result.runtime_tables), 1)
        self.assertEqual(
            result.runtime_tables[result.primary_table_id].symbol,
            "calib_table_b",
        )
        # The untouched table remains a static candidate, not runtime.
        self.assertEqual(len(result.candidates), 2)
        for table in result.runtime_tables.values():
            self.assertEqual(table.evidence, "runtime")

    def test_missing_points_remain_unknown(self):
        base = self._addr("b")
        trace = (
            f"run-x R 0x{base:x} 0xabcd\n"
            f"run-x R 0x{base + 8:x} 0x22\n"
        )
        report = build_run_report(self.path, "run-x", trace)
        states = {p["index"]: p["state"] for p in report["runtime"]["points"]}
        self.assertEqual(states[0], "observed")
        self.assertEqual(states[1], "unknown")
        self.assertEqual(states[2], "observed")
        counts = report["point_state_counts"]
        self.assertEqual(counts["observed"], 2)
        self.assertEqual(counts["unknown"], 1)

    def test_window_is_bounded_and_overflow_counted(self):
        base = self._big_addr()
        lines = "\n".join(
            f"run-x R 0x{base + 4 * i:x} 0x{i:x}" for i in range(120)
        )
        report = build_run_report(self.big_path, "run-x", lines)
        used = report["runtime"]["used_table"]
        self.assertEqual(used["observed_count"], MAX_OBSERVATION_POINTS)
        self.assertEqual(used["access_count"], 120)
        self.assertEqual(report["dropped_points"], 120 - MAX_OBSERVATION_POINTS)
        self.assertEqual(len(report["runtime"]["points"]), MAX_OBSERVATION_POINTS)

    def test_report_within_total_budget(self):
        base = self._big_addr()
        lines = "\n".join(
            f"run-x R 0x{base + 4 * i:x} 0x{i:x}"
            for i in range(MAX_OBSERVATION_POINTS)
        )
        report = build_run_report(self.big_path, "run-x", lines)
        self.assertLess(len(serialize_report(report)), TOTAL_BUDGET_BYTES)

    def test_runs_are_isolated(self):
        trace = (
            f"run-1 R 0x{self._addr('a'):x} 0xabcd\n"
            f"run-2 R 0x{self._addr('b'):x} 0xabcd\n"
        )
        report = build_run_report(self.path, "run-1", trace)
        self.assertEqual(
            report["runtime"]["used_table"]["symbol"], "calib_table_a"
        )
        self.assertEqual(
            report["runtime"]["used_table"]["access_count"], 1
        )

    def test_no_access_keeps_identity_unknown(self):
        report = build_run_report(self.path, "run-empty", "")
        self.assertIsNone(report["used_table_id"])
        self.assertEqual(
            report["conclusion"]["status"], "no_table_observed"
        )
        # Static list remains available even with no runtime evidence.
        self.assertEqual(len(report["static_candidates"]), 2)

    def test_late_and_out_of_order_events_do_not_extend_window(self):
        _, candidates = self._candidates()
        base = self._addr("a")
        trace = parse_trace(
            "\n".join(
                [
                    f"run-x R 0x{base + 4 * 2:x} 0x12",  # index 2 first
                    f"run-x R 0x{base:x} 0xabcd",        # index 0 late
                    "# comment",
                    f"run-x W 0x{base + 4:x}",           # write ignored
                ]
            )
        )
        result = resolve_run("run-x", trace, candidates)
        points = result.points_view()
        self.assertEqual([p["index"] for p in points], [0, 1, 2])
        self.assertEqual(points[1]["state"], "unknown")
        self.assertEqual(result.writes, 1)

    def _addr(self, which: str) -> int:
        _, candidates = self._candidates()
        symbol = "calib_table_a" if which == "a" else "calib_table_b"
        return next(c.vaddr for c in candidates if c.symbol == symbol)

    def _big_addr(self) -> int:
        with open(self.big_path, "rb") as stream:
            elffile = ELFFile(stream)
            identity = read_image_identity(self.big_path, elffile)
            candidates = catalog_candidates(elffile, identity.sha256)
        return next(
            c.vaddr for c in candidates if c.symbol == "calib_table_a"
        )


if __name__ == "__main__":
    unittest.main()
