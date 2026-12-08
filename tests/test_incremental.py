import json
import unittest
import uuid
from pathlib import Path

import shutil

from lean_interact.config import LeanREPLConfig
from lean_interact.interface import Command
from lean_interact.incremental import (
    Block,
    CheckStatus,
    IncrementalChecker,
    parse_blocks,
    split_top_level_blocks,
)
from lean_interact.server import AutoLeanServer

REPL_PATH = r"E:\GSB\lowlevel-formal-20261209\tools\lean-interact-repl"


def make_config() -> LeanREPLConfig:
    return LeanREPLConfig(local_repl_path=REPL_PATH, build_repl=False)


# Initial exercise file: a boundary helper + two short lemmas, one relying on it.
INITIAL = """-- exercise file
def boundary (n : Nat) : Nat := n + 1

theorem lemma_one (n : Nat) : boundary n = n + 1 := rfl

theorem lemma_two (n : Nat) : boundary n = n + 1 := by
  unfold boundary
  rfl
"""

UNRELATED = """-- exercise file (edited comment only)
def boundary (n : Nat) : Nat := n + 1

theorem lemma_one (n : Nat) : boundary n = n + 1 := rfl

theorem lemma_two (n : Nat) : boundary n = n + 1 := by
  unfold boundary
  rfl
"""

# Boundary behavior changes: `boundary` now adds 2. Both lemmas must be re-checked.
BOUNDARY_CHANGED = """-- exercise file (edited comment only)
def boundary (n : Nat) : Nat := n + 2

theorem lemma_one (n : Nat) : boundary n = n + 1 := rfl

theorem lemma_two (n : Nat) : boundary n = n + 1 := by
  unfold boundary
  rfl
"""

# Proofs are fixed to match the new boundary behavior.
PROOFS_FIXED = """-- exercise file (edited comment only)
def boundary (n : Nat) : Nat := n + 2

theorem lemma_one (n : Nat) : boundary n = n + 2 := rfl

theorem lemma_two (n : Nat) : boundary n = n + 2 := by
  unfold boundary
  rfl
"""


class TestParser(unittest.TestCase):
    def test_splits_top_level_blocks(self):
        blocks = split_top_level_blocks("def a := 1\ndef b := 2\n")
        self.assertEqual(len(blocks), 2)
        self.assertEqual(blocks[0][1], 1)
        self.assertEqual(blocks[1][1], 2)

    def test_multiline_declaration_is_one_block(self):
        source = "theorem t (n : Nat) : True := by\n  trivial\n#eval 1\n"
        blocks = parse_blocks(source)
        self.assertEqual(len(blocks), 2)
        self.assertIn("theorem", blocks[0].raw_text)
        self.assertEqual(blocks[0].start_line, 1)
        self.assertEqual(blocks[0].end_line, 2)

    def test_comment_only_change_keeps_identity(self):
        first = parse_blocks("def a := 1 -- old\n")
        second = parse_blocks("def a := 1 -- new\n")
        self.assertEqual(first[0].block_id, second[0].block_id)


class TestIncrementalAcceptance(unittest.TestCase):
    def setUp(self):
        base = Path.cwd() / "tmp_tests"
        base.mkdir(exist_ok=True)
        self.tmp = base / f"incr_{uuid.uuid4().hex[:10]}"
        self.tmp.mkdir()
        self.lean_file = self.tmp / "Exercise.lean"
        self.storage = self.tmp / "state.json"
        self.lean_file.write_text(INITIAL, encoding="utf-8")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_four_round_acceptance(self):
        with IncrementalChecker(make_config(), self.storage) as checker:
            # Round 0: initial passing exercise, full check.
            report = checker.check_full_file(self.lean_file, revision_label="r0")
            self.assertEqual(sorted(report.declarations), ["boundary", "lemma_one", "lemma_two"])
            self.assertTrue(all(result.is_valid for result in report.declarations.values()))
            self.assertEqual(report.lean_requests, 4)  # one request per top-level block

            # The retained single FileCommand call works against a clean session.
            clean = checker.run_file_command(self.lean_file)
            self.assertEqual(
                sorted(declaration.full_name for declaration in clean.declarations),
                ["boundary", "lemma_one", "lemma_two"],
            )

            # Round 1: unrelated comment edit -> zero Lean requests, all reused.
            report1 = checker.check_file(self.lean_file, source=UNRELATED, revision_label="r1")
            self.assertEqual(report1.lean_requests, 0)
            self.assertEqual(report1.reused_names, ["boundary", "lemma_one", "lemma_two"])
            self.assertEqual(report1.checked_names, [])
            self.assertEqual(
                {name: result.reused_from for name, result in report1.declarations.items()},
                {"boundary": "r0", "lemma_one": "r0", "lemma_two": "r0"},
            )
            # Reused conclusions carry no current-round diagnostics.
            self.assertTrue(all(not result.diagnostics for result in report1.unaffected))

            # Round 2: boundary definition changes -> both dependent lemmas affected.
            report2 = checker.check_file(self.lean_file, source=BOUNDARY_CHANGED, revision_label="r2")
            self.assertEqual(set(report2.checked_names), {"boundary", "lemma_one", "lemma_two"})
            self.assertEqual(report2.reused_names, [])
            self.assertEqual(report2.declarations["boundary"].status, CheckStatus.VALID)
            self.assertEqual(report2.declarations["lemma_one"].status, CheckStatus.ERROR)
            self.assertEqual(report2.declarations["lemma_two"].status, CheckStatus.ERROR)
            error_lines = {result.start_line for result in report2.errors()}
            self.assertIn(4, error_lines)  # lemma_one line
            self.assertIn(6, error_lines)  # lemma_two line

            # Round 3: proofs completed -> valid again, boundary itself unchanged/reused.
            report3 = checker.check_file(self.lean_file, source=PROOFS_FIXED, revision_label="r3")
            self.assertEqual(set(report3.checked_names), {"lemma_one", "lemma_two"})
            self.assertEqual(report3.reused_names, ["boundary"])
            self.assertTrue(all(result.is_valid for result in report3.declarations.values()))

    def test_delete_and_readd_same_named_declaration(self):
        with IncrementalChecker(make_config(), self.storage) as checker:
            checker.check_full_file(self.lean_file, revision_label="r0")

            without_lemma = INITIAL.replace(
                "theorem lemma_one (n : Nat) : boundary n = n + 1 := rfl\n\n", ""
            )
            report_gone = checker.check_file(self.lean_file, source=without_lemma, revision_label="r1")
            self.assertIn("lemma_one", report_gone.removed_names)

            report_back = checker.check_file(self.lean_file, source=INITIAL, revision_label="r2")
            self.assertIn("lemma_one", report_back.reintroduced_names)
            self.assertTrue(report_back.declarations["lemma_one"].reintroduced)
            self.assertIn("lemma_one", report_back.checked_names)
            # Persisted state allows tracing the commit that re-introduced it.
            on_disk = json.loads(self.storage.read_text(encoding="utf-8"))
            self.assertEqual(on_disk[str(self.lean_file)]["declarations"]["lemma_one"]["revision"], "r2")

    def test_state_count_bounded_and_cheaper_than_full(self):
        many = "\n".join(f"theorem womp{i} : True := trivial" for i in range(60))
        big_file = self.tmp / "Many.lean"
        big_file.write_text(many, encoding="utf-8")
        with IncrementalChecker(make_config(), self.storage, max_live_environments=8) as checker:
            first = checker.check_full_file(big_file, revision_label="v0")
            full_requests = first.lean_requests

            edited = "-- unrelated header comment\n" + many
            second = checker.check_file(big_file, source=edited, revision_label="v1")
            self.assertEqual(second.lean_requests, 0)
            self.assertLess(second.lean_requests, full_requests)
            self.assertLessEqual(len(checker._checkpoints), checker.max_live_environments)
            self.assertLessEqual(len(checker._session_cache.keys()), checker.max_live_environments)

    def test_matches_clean_lean_session_every_round(self):
        revisions = [
            ("r0", INITIAL),
            ("r1", UNRELATED),
            ("r2", BOUNDARY_CHANGED),
            ("r3", PROOFS_FIXED),
        ]
        with IncrementalChecker(make_config(), self.storage) as checker:
            clean = AutoLeanServer(config=make_config())
            try:
                for label, source in revisions:
                    report = (
                        checker.check_full_file(self.lean_file, source=source, revision_label=label)
                        if label == "r0"
                        else checker.check_file(self.lean_file, source=source, revision_label=label)
                    )
                    # Ground truth from a clean session on the whole file.
                    clean_response = clean.run(Command(cmd=source, declarations=True))
                    # Map each clean-session error to its enclosing declaration line.
                    clean_error_decl_lines = set()
                    for message in clean_response.get_errors():
                        for declaration in clean_response.declarations:
                            if declaration.range.start.line <= message.start_pos.line <= declaration.range.finish.line:
                                clean_error_decl_lines.add(declaration.range.start.line)
                    incremental_error_lines = {
                        result.start_line
                        for result in report.declarations.values()
                        if result.checked and result.status is CheckStatus.ERROR
                    }
                    self.assertEqual(
                        incremental_error_lines,
                        clean_error_decl_lines,
                        f"error positions diverge at revision {label}",
                    )
                    clean_names = {d.full_name for d in clean_response.declarations}
                    self.assertEqual(set(report.declarations), clean_names)
            finally:
                clean.kill()


if __name__ == "__main__":
    unittest.main()
