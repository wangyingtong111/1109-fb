"""Kernel-backed checks for the streaming pairing specification.

These tests run the shipped Lean file (`lean_interact/lean/Streaming.lean`)
through a real Lean REPL, so they only run when a Lean toolchain is available.
They verify the three things the task asks a downstream declaration to be able
to do:

* reuse a *general* statement that does not depend on the two lists happening
  to have equal length;
* keep already-confirmed pairs stable when a later batch is added;
* distinguish a genuine cross-batch pairing from the naive per-batch zip.
"""

import os
import time
import unittest
from pathlib import Path

from lean_interact.interface import Command, LeanError
from lean_interact.pairing import (
    install_streaming_spec,
    pair_all,
    run_batches,
    streaming_spec_source,
)

SPEC_PATH = Path(__file__).resolve().parent.parent / "src" / "lean_interact" / "lean" / "Streaming.lean"


def _lean_tools_root() -> Path | None:
    root = os.environ.get("LEAN_INTERACT_TOOLS_ROOT")
    if root and Path(root).exists():
        return Path(root)
    return None


class TestStreamingLeanSpec(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tools = _lean_tools_root()
        if tools is None:
            raise unittest.SkipTest("Set LEAN_INTERACT_TOOLS_ROOT to run the Lean kernel checks.")
        from lean_interact.config import LeanREPLConfig
        from lean_interact.server import LeanServer

        cls.config = LeanREPLConfig(
            local_repl_path=tools / "lean-interact-repl",
            build_repl=False,
            cache_dir=tools / "lean-interact-cache",
            lake_path=tools / "lean" / "lean-4.33.1-windows" / "bin" / "lake.exe",
        )
        cls.server = LeanServer(cls.config)
        cls.spec = streaming_spec_source()
        start = time.perf_counter()
        response = cls.server.run(Command(cmd=cls.spec))
        cls.elapsed = time.perf_counter() - start
        assert not isinstance(response, LeanError), response.message
        assert not response.has_errors(), response.get_errors()
        cls.spec_env = response.env

    @classmethod
    def tearDownClass(cls):
        if hasattr(cls, "server"):
            cls.server.kill()

    def _check(self, cmd: str) -> None:
        response = self.server.run(Command(cmd=cmd, env=self.spec_env))
        self.assertNotIsInstance(response, LeanError)
        self.assertFalse(response.has_errors(), [m.data for m in response.get_errors()])

    def test_spec_compiles_without_errors(self):
        self.assertFalse(self.spec_env is None)

    def test_spec_compiles_in_time_budget(self):
        # The task budget is 15 s for 200 short requests; a single compile of
        # the whole specification is well inside that.
        self.assertLess(self.elapsed, 15.0)

    def test_general_statement_reusable_with_unequal_lengths(self):
        # A downstream declaration uses the general residual theorem, with no
        # equal-length assumption, on two symbolic (not concrete) lists.
        self._check(
            """
open LeanInteract.Pairing
theorem downstream (L R : List Nat) :
    (pairAll (idxFrom 0 L) (idxFrom 0 R)).snd.fst = (idxFrom 0 L).drop (idxFrom 0 R).length :=
  pairAll_residual_left _ _
"""
        )

    def test_split_invariance_reusable(self):
        # Any number of batches agrees with the whole-stream reconciliation.
        self._check(
            """
open LeanInteract.Pairing
theorem downstream_split (bs : List (Batch Nat Nat)) :
    (runBatches bs ([], [], [])).fst = (pairAll (flattenLefts bs) (flattenRights bs)).fst :=
  runBatches_pairs_eq bs
"""
        )

    def test_naive_per_batch_zip_rejected(self):
        # The equality the naive approach would need is provably false.
        self._check(
            """
open LeanInteract.Pairing
example :
    (pairAll (idxFrom 0 ([1, 2] : List Nat)) (idxFrom 0 ([7, 8] : List Nat))).fst
      ≠ (pairAll (idxFrom 0 ([1, 2] : List Nat)) (idxFrom 0 ([7] : List Nat))).fst
        ++ (pairAll (idxFrom 0 ([9] : List Nat)) (idxFrom 0 ([8] : List Nat))).fst := by
  decide
"""
        )

    def test_cross_batch_concrete_pairs(self):
        self._check(
            """
open LeanInteract.Pairing
example :
    (pairAll (idxFrom 0 ([1, 2] : List Nat)) (idxFrom 0 ([7, 8] : List Nat))).fst
      = [⟨1, 0, 7, 0⟩, ⟨2, 1, 8, 1⟩] := by decide
"""
        )

    def test_install_helper_returns_usable_env(self):
        # `install_streaming_spec` compiles the file in a live session and the
        # returned environment can be reused by a later declaration.
        env = install_streaming_spec(self.server)
        response = self.server.run(
            Command(
                cmd=(
                    "open LeanInteract.Pairing in\n"
                    "theorem uses_helper (L R : List Nat) :\n"
                    "    (pairAll (idxFrom 0 L) (idxFrom 0 R)).snd.fst = (idxFrom 0 L).drop (idxFrom 0 R).length :=\n"
                    "  pairAll_residual_left _ _"
                ),
                env=env,
            )
        )
        self.assertNotIsInstance(response, LeanError)
        self.assertFalse(response.has_errors(), [m.data for m in response.get_errors()])


class TestPythonMatchesLeanModel(unittest.TestCase):
    """The Python model must reproduce the concrete facts proven in Lean."""

    def test_cross_batch_value_matches_lean(self):
        # Same fixture the Lean development uses: [(1,7), (2,8)] not [(1,7), (9,8)].
        report = run_batches([([1, 2], [7]), ([9], [8])])
        self.assertEqual([(p.left, p.right) for p in report.pairs], [(1, 7), (2, 8)])

    def test_indices_match_lean_index_model(self):
        # Lean's `Pair` carries leftIdx/rightIdx; the Python `ConfirmedPair` does too.
        report = pair_all([1, 2], [7, 8])
        self.assertEqual(
            [(p.left, p.left_index, p.right, p.right_index) for p in report.pairs],
            [(1, 0, 7, 0), (2, 1, 8, 1)],
        )


if __name__ == "__main__":
    unittest.main()
