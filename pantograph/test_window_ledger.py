import os
import shutil
import unittest
from pathlib import Path
from unittest import mock

from .message import Severity
from .window_ledger import (
    ACCEPTANCE_LIMIT_SECONDS,
    CLOSED_ZERO,
    CONFLICT,
    EMPTY_CLOSED,
    EQUIVALENT_FACT,
    KNOWN_LEAN_EXECUTABLE,
    OVERLAPPING_CONFLICT,
    RECORD_LIMIT_BYTES,
    SAME_OUTPUT_DIFFERENT_BINDING,
    SPEC_PATH,
    ConflictFact,
    IntervalInput,
    Member,
    MissingRange,
    WindowInput,
    WindowLedger,
    WindowLedgerError,
    benchmark_window_ledger,
    build_benchmark_ledger,
    compare_reports,
    render_generated_lean,
    render_verification_source,
    run_lean_source,
)


def lean_executable() -> str | None:
    configured = os.environ.get("WINDOW_LEDGER_LEAN")
    if configured and Path(configured).exists():
        return configured
    discovered = shutil.which("lean")
    if discovered:
        return discovered
    if KNOWN_LEAN_EXECUTABLE.exists():
        return str(KNOWN_LEAN_EXECUTABLE)
    return None


class TestWindowLedgerModel(unittest.TestCase):
    def test_plain_sum_usage_remains_unchanged(self):
        self.assertEqual(sum([0, 0]), 0)
        self.assertEqual(sum([6, -6]), 0)
        self.assertEqual(sum([]), 0)

    def test_nonnegative_zero_keeps_indices_and_duplicates(self):
        ledger = WindowLedger()
        report = ledger.add(WindowInput.from_values("good", [0, 0]))

        self.assertEqual(report.status, CLOSED_ZERO)
        self.assertEqual(report.total, 0)
        self.assertEqual(
            [(fact.index, fact.value) for fact in report.zero_facts],
            [(0, 0), (1, 0)],
        )
        self.assertEqual(
            [member.index for member in report.scopes[0].members], [0, 1]
        )
        self.assertIsNotNone(ledger.zero_member("good", 0))
        self.assertIsNotNone(ledger.zero_member("good", 1))

    def test_canceled_pair_keeps_true_sum_and_earliest_conflict(self):
        report = WindowLedger().add(
            WindowInput.from_values("canceled", [6, -6])
        )

        self.assertEqual(report.status, CONFLICT)
        self.assertEqual(report.total, 0)
        self.assertEqual(report.zero_facts, ())
        conflict = report.conflicts[0]
        self.assertIsInstance(conflict, ConflictFact)
        self.assertEqual(conflict.total, 0)
        self.assertEqual(conflict.first_conflict, Member(0, 6))
        self.assertEqual(conflict.first_negative, Member(1, -6))

    def test_earliest_conflict_is_first_nonzero_not_first_negative(self):
        report = WindowLedger().add(
            WindowInput.from_values("ordered", [0, 6, -6])
        )
        self.assertEqual(report.conflicts[0].first_conflict, Member(1, 6))
        self.assertEqual(report.conflicts[0].first_negative, Member(2, -6))

    def test_empty_interval_has_explicit_boundary(self):
        report = WindowLedger().add(
            WindowInput.from_values("empty", [], start=31)
        )
        scope = report.scopes[0]

        self.assertEqual(report.status, EMPTY_CLOSED)
        self.assertEqual(scope.start, 31)
        self.assertEqual(scope.stop, 31)
        self.assertEqual(scope.members, ())
        self.assertEqual(report.zero_facts, ())

    def test_missing_range_only_changes_that_range(self):
        ledger = WindowLedger()
        report = ledger.add(
            WindowInput.from_slots("sparse", [0, 0, None, 6, -6])
        )

        self.assertEqual(report.input.missing, (MissingRange(2, 3),))
        self.assertEqual(
            [(scope.status, scope.start, scope.stop) for scope in report.scopes],
            [(CLOSED_ZERO, 0, 2), (CONFLICT, 3, 5)],
        )
        self.assertEqual(
            [(fact.index,) for fact in report.zero_facts], [(0,), (1,)]
        )
        self.assertFalse(report.coverage_complete)

    def test_independent_partitions_share_closed_member_fact(self):
        ledger = WindowLedger()
        first = ledger.add(
            WindowInput(
                "source",
                members=(),
                partition_id="partition-a",
                intervals=(
                    IntervalInput.create("good-prefix", 0, [0, 0]),
                    IntervalInput.create("canceled-tail", 2, [6, -6]),
                ),
            )
        )
        second = ledger.add(
            WindowInput(
                "source",
                members=(),
                partition_id="partition-b",
                intervals=(
                    IntervalInput.create("single-zero", 0, [0]),
                    IntervalInput.create("mixed-tail", 1, [0, 6, -6]),
                ),
            )
        )

        self.assertEqual(first.status, "mixed")
        self.assertEqual(second.status, "mixed")
        self.assertEqual(ledger.zero_member("source", 1).scope_id, "good-prefix")
        comparison = ledger.compare(first.report_id, second.report_id)
        self.assertEqual(comparison.relation, EQUIVALENT_FACT)
        self.assertEqual(comparison.shared_zero_indices, (0, 1))

    def test_read_order_does_not_change_canonical_fact(self):
        ledger = WindowLedger()
        canonical = ledger.add(WindowInput.from_values("order", [0, 0]))
        reordered = ledger.add(
            WindowInput(
                "order",
                members=(Member(1, 0), Member(0, 0)),
                partition_id="read-order",
            )
        )
        comparison = ledger.compare(canonical.report_id, reordered.report_id)
        self.assertEqual(comparison.relation, EQUIVALENT_FACT)
        self.assertEqual(comparison.shared_zero_indices, (0, 1))

    def test_equal_sum_keeps_separate_premises_and_ranges(self):
        good = WindowLedger().add(WindowInput.from_values("good", [0, 0]))
        canceled = WindowLedger().add(
            WindowInput.from_values("canceled", [6, -6])
        )
        empty = WindowLedger().add(WindowInput.from_values("empty", []))

        comparison = compare_reports(good, canceled)
        self.assertEqual(comparison.relation, SAME_OUTPUT_DIFFERENT_BINDING)
        self.assertTrue(comparison.same_total)
        self.assertEqual(comparison.shared_zero_indices, ())

        empty_comparison = compare_reports(good, empty)
        self.assertEqual(
            empty_comparison.relation, SAME_OUTPUT_DIFFERENT_BINDING
        )

    def test_equal_members_under_different_window_ids_stay_bound(self):
        first = WindowLedger().add(WindowInput.from_values("first", [0, 0]))
        second = WindowLedger().add(WindowInput.from_values("second", [0, 0]))
        comparison = compare_reports(first, second)
        self.assertEqual(
            comparison.relation, SAME_OUTPUT_DIFFERENT_BINDING
        )
        self.assertEqual(comparison.shared_zero_indices, ())

    def test_revised_same_source_index_is_conflict_not_rewrite(self):
        ledger = WindowLedger()
        original = ledger.add(WindowInput.from_values("source", [0, 0]))
        revised = ledger.add(
            WindowInput.from_values("source", [0, 1], partition_id="revised")
        )
        comparison = ledger.compare(original.report_id, revised.report_id)
        self.assertEqual(comparison.relation, OVERLAPPING_CONFLICT)
        self.assertEqual(comparison.conflicting_indices, (1,))
        self.assertEqual(ledger.zero_member("source", 1).value, 0)

    def test_report_id_cannot_be_silently_rewritten(self):
        ledger = WindowLedger()
        ledger.add(WindowInput.from_values("same", [0, 0]))
        with self.assertRaises(WindowLedgerError):
            ledger.add(WindowInput.from_values("same", [0, 1]))

    def test_members_must_match_interval_partition(self):
        with self.assertRaises(WindowLedgerError):
            WindowInput(
                "bad",
                members=(Member(0, 0),),
                intervals=(IntervalInput.create("part", 0, [1]),),
            )
        with self.assertRaises(WindowLedgerError):
            WindowInput(
                "overlap",
                members=(),
                intervals=(
                    IntervalInput.create("a", 0, [0]),
                    IntervalInput.create("b", 0, [0]),
                ),
            )

    def test_duplicate_index_is_rejected(self):
        with self.assertRaises(WindowLedgerError):
            WindowInput("duplicate", members=(Member(0, 0), Member(0, 0)))

    def test_benchmark_records_stay_under_limit(self):
        ledger = build_benchmark_ledger(200)
        closed = sum(
            1
            for report in ledger.reports
            for scope in report.scopes
            if scope.status in (CLOSED_ZERO, EMPTY_CLOSED)
        )
        self.assertEqual(len(ledger), 200)
        self.assertGreaterEqual(closed, 200)
        self.assertLess(ledger.record_bytes(), RECORD_LIMIT_BYTES)
        self.assertLess(ledger.record_bytes(), 12 * 1024 * 1024)

    def test_generated_source_reuses_general_theorems(self):
        ledger = WindowLedger()
        report = ledger.add(WindowInput.from_values("render", [0, 0]))
        source = render_verification_source([report])
        generated = render_generated_lean([report])

        self.assertIn("theorem all_zero_of_nonneg_sum_zero", source)
        self.assertIn(
            "Pantograph.WindowLedger.interval_all_zero_of_nonneg_sum_zero",
            generated,
        )
        self.assertIn("_zero :", generated)
        self.assertIn("_index_0_membership", generated)
        self.assertIn("_index_0_zero", generated)
        self.assertIn("_index_1_zero", generated)
        self.assertTrue(
            generated.rstrip().endswith("end Pantograph.WindowLedger.Generated")
        )


@unittest.skipUnless(lean_executable(), "Lean 4 executable is unavailable")
class TestWindowLedgerLeanKernel(unittest.TestCase):
    executable_path = lean_executable()

    def test_packaged_spec_compiles_in_fresh_session(self):
        result = run_lean_source(
            SPEC_PATH.read_text(encoding="utf-8"),
            executable=self.executable_path,
            timeout=60,
        )
        self.assertTrue(result.ok, result.error_lines)
        self.assertLess(result.elapsed_seconds, ACCEPTANCE_LIMIT_SECONDS)

    def test_generated_canonical_claims_compile(self):
        ledger = WindowLedger()
        reports = [
            ledger.add(WindowInput.from_values("lean-good", [0, 0])),
            ledger.add(WindowInput.from_values("lean-cancel", [6, -6])),
            ledger.add(WindowInput.from_values("lean-empty", [])),
        ]
        result = run_lean_source(
            render_verification_source(reports),
            executable=self.executable_path,
            timeout=60,
        )
        self.assertTrue(result.ok, result.error_lines)

    def test_200_input_budget(self):
        result = benchmark_window_ledger(
            200,
            verify_lean=True,
            lean_executable=self.executable_path,
        )
        self.assertTrue(result["ok"], result.get("lean_error"))
        self.assertLess(
            result["lean_elapsed_seconds"], ACCEPTANCE_LIMIT_SECONDS
        )
        self.assertLess(result["record_bytes"], RECORD_LIMIT_BYTES)
        self.assertEqual(result["closed_interval_conclusions"], 250)


class TestPantographServerIntegration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.repl = os.environ.get("PANTOGRAPH_REPL")
        cls.lean_path = os.environ.get("PANTOGRAPH_LEAN_PATH")
        known_repl = Path(
            r"F:\GSB\rt-1212\tools\pantograph-source\.lake\build\bin\repl.exe"
        )
        known_lean = Path(
            r"F:\GSB\rt-1212\tools\lean\lean-4.33.1-windows\lib\lean"
        )
        if not cls.repl and known_repl.exists():
            cls.repl = str(known_repl)
        if not cls.lean_path and known_lean.exists():
            cls.lean_path = str(known_lean)
        if not cls.repl or not Path(cls.repl).exists():
            cls.repl = str(
                Path(__file__).resolve().parent / "pantograph-repl.exe"
            )
        if not Path(cls.repl).exists():
            raise unittest.SkipTest("Pantograph REPL executable is unavailable")

    def test_server_loads_spec_and_checks_reports(self):
        import pantograph.server as server_module
        from .server import Server

        ledger = WindowLedger()
        reports = [
            ledger.add(WindowInput.from_values("server-good", [0, 0])),
            ledger.add(WindowInput.from_values("server-cancel", [6, -6])),
        ]
        try:
            with mock.patch.object(
                server_module,
                "_get_proc_path",
                return_value=Path(self.repl),
            ):
                server = Server(
                    imports=["Init"],
                    lean_path=self.lean_path,
                    timeout=30,
                )
        except PermissionError as exc:
            self.skipTest(f"sandbox blocked Pantograph subprocess pipes: {exc}")

        try:
            units = server.install_window_ledger_spec()
            self.assertFalse(
                any(
                    message.severity == Severity.ERROR
                    for unit in units
                    for message in unit.messages
                )
            )
            checked = server.check_window_ledger_reports(
                reports, install_spec=False
            )
            self.assertFalse(
                any(
                    message.severity == Severity.ERROR
                    for unit in checked
                    for message in unit.messages
                )
            )
            reference, = server.check_compile(
                "example : Pantograph.WindowLedger.AllIndexedZero "
                "Pantograph.WindowLedger.goodZeroWindow := "
                "Pantograph.WindowLedger.goodZeroWindow_memberZero"
            )
            self.assertEqual(reference.messages, [])
        finally:
            server._close()


if __name__ == "__main__":
    unittest.main()
