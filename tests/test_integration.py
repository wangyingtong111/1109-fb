"""End-to-end tests against the real sertop REPL and sercomp compiler.

These are skipped automatically when the Coq toolchain is not reachable, so the
pure-logic suite still runs in environments without Coq.
"""

import os
import shutil
import unittest
from pathlib import Path

from goaldiff.backends.sercomp_backend import verify_file
from goaldiff.backends.sertop_backend import NARROW, WIDE, extract
from goaldiff.core.obligations import diff_results

ROOT = Path(__file__).resolve().parent.parent
SAMPLES = ROOT / "goaldiff" / "samples"

COQ_AVAILABLE = shutil.which("sertop") is not None and \
    shutil.which("sercomp") is not None

# On the provided Windows toolchain the binaries are on PATH but COQLIB is not
# exported; without it both entry points fail to locate the prelude, so treat
# a missing/empty COQLIB as "toolchain not runnable here" and skip cleanly.
if COQ_AVAILABLE and not os.environ.get("COQLIB"):
    COQ_AVAILABLE = False

skip_without_coq = unittest.skipUnless(
    COQ_AVAILABLE, "sertop/sercomp not found on PATH")


@skip_without_coq
class SertopExtractionTest(unittest.TestCase):
    def test_extracts_goals_from_real_session(self):
        source = (SAMPLES / "hyp_version_a.v").read_text(encoding="utf-8")
        result = extract([source], profile=WIDE, fpath="hyp_version_a.v")
        self.assertTrue(result.ok, result.error)
        self.assertTrue(result.steps)
        with_goals = [s for s in result.steps if s.obligations]
        self.assertTrue(with_goals)
        first = with_goals[0].obligations[0]
        names = {n for (names, _b, _t) in first.raw_hypotheses for n in names}
        self.assertIn("H", names)

    def test_wide_and_narrow_share_fingerprints_but_differ_in_layout(self):
        source = (SAMPLES / "equality.v").read_text(encoding="utf-8")
        wide = extract([source], profile=WIDE, fpath="equality.v")
        narrow = extract([source], profile=NARROW, fpath="equality.v")
        self.assertTrue(wide.ok and narrow.ok)
        diffs = diff_results(wide, narrow)
        # Every aligned step has the same obligations; at least one differs
        # only at the raw-string (layout) level.
        self.assertTrue(any(d.status == "layout" for d in diffs))
        self.assertFalse(any(d.status == "changed" for d in diffs))


@skip_without_coq
class ObligationControlTest(unittest.TestCase):
    def test_same_named_hypothesis_type_change_is_detected(self):
        a = extract([(SAMPLES / "hyp_version_a.v").read_text(encoding="utf-8")],
                    fpath="a.v")
        b = extract([(SAMPLES / "hyp_version_b.v").read_text(encoding="utf-8")],
                    fpath="b.v")
        diffs = diff_results(a, b)
        self.assertTrue(any(d.status == "changed" for d in diffs))
        located = [d for d in diffs if d.status == "changed"]
        self.assertTrue(
        any("hypothesis" in (d.detail or "") for d in located))

    def test_display_rename_is_not_a_new_obligation(self):
        a = extract([(SAMPLES / "hyp_version_a.v").read_text(encoding="utf-8")],
                    fpath="a.v")
        renamed = extract(
            [(SAMPLES / "hyp_renamed.v").read_text(encoding="utf-8")],
            fpath="r.v")
        diffs = diff_results(a, renamed)
        self.assertFalse(any(d.status == "changed" for d in diffs))


@skip_without_coq
class SercompVerificationTest(unittest.TestCase):
    def test_partial_failure_keeps_confirmed_steps(self):
        # A valid first sentence followed by an unparseable chunk: sertop
        # skips the offending sentence but keeps the steps it confirmed.
        good = extract(["Check nat."], profile=WIDE, fpath="good.v")
        partial = extract(
            ["Check nat.", "This is not valid Coq syntax ."],
            profile=WIDE, fpath="partial.v")
        self.assertTrue(partial.steps)
        # The confirmed sentence survives on both sides; the failed run simply
        # stops earlier, which the diff surfaces as an aligned region only.
        self.assertEqual(partial.steps[0].sentence,
                         good.steps[0].sentence)
        self.assertLessEqual(len(partial.steps), len(good.steps) + 1)

    def test_compiles_valid_sample(self):
        result = verify_file(SAMPLES / "equality.v")
        self.assertTrue(result.ok, result.stderr or result.stdout)

    def test_rejects_broken_proof(self):
        workdir = ROOT / "goaldiff" / "_work" / "test_bad"
        workdir.mkdir(parents=True, exist_ok=True)
        bad = workdir / "bad.v"
        bad.write_text(
            "Lemma bad n : n + 0 = n.\nProof. reflexivity. Qed.\n",
            encoding="utf-8")
        result = verify_file(bad)
        self.assertFalse(result.ok)
        self.assertNotEqual(result.returncode, 0)


if __name__ == "__main__":
    unittest.main()
