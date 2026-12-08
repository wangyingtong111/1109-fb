import os
import shutil
import subprocess
import unittest
from pathlib import Path

from lean_interact import FileCommand, LeanREPLConfig, LeanServer
from lean_interact.interface import (
    GapLocation,
    Pos,
    Range,
    DeclarationInfo,
    DeclModifiers,
    DeclSignature,
    ScopeInfo,
    declaration_for_position,
)

FIXTURE_DIR = Path(__file__).resolve().parent / "lean_fixtures"
GAP_TRACKING_FILE = FIXTURE_DIR / "gap_tracking.lean"
MACRO_GAP_FILE = FIXTURE_DIR / "macro_gap.lean"
WORK_DIR = Path(__file__).resolve().parent.parent / ".test_tmp"


def _make_config() -> LeanREPLConfig:
    # Allow fully offline runs against a prebuilt REPL (CI / sandboxed setups).
    local_repl = os.environ.get("LEAN_INTERACT_REPL_PATH")
    if local_repl:
        return LeanREPLConfig(local_repl_path=local_repl, verbose=False, build_repl=False)
    return LeanREPLConfig(verbose=False)


class TestGapTracking(unittest.TestCase):
    def test_declaration_for_position_uses_ranges(self):
        def make_decl(name: str, line: int, start_col: int, finish_col: int, synthetic=False):
            rng = Range(
                synthetic=synthetic,
                start=Pos(line=line, column=start_col),
                finish=Pos(line=line, column=finish_col),
            )
            return DeclarationInfo(
                pp=name,
                range=rng,
                scope=ScopeInfo(
                    var_decls=[],
                    include_vars=[],
                    omit_vars=[],
                    level_names=[],
                    curr_namespace="[anonymous]",
                    open_decl=[],
                ),
                name=name,
                full_name=name,
                kind="theorem",
                modifiers=DeclModifiers(),
                signature=DeclSignature(pp="", constants=[], range=rng),
            )

        declarations = [
            make_decl("short_a", 1, 0, 33),
            make_decl("short_b", 1, 34, 115),
            make_decl("_aux_macro", 1, 0, 40, synthetic=True),
        ]
        # Same line, disjoint ranges: each position maps to its own declaration.
        self.assertEqual(
            declaration_for_position(declarations, Pos(line=1, column=10)).full_name, "short_a"
        )
        self.assertEqual(
            declaration_for_position(declarations, Pos(line=1, column=60)).full_name, "short_b"
        )
        # A comment / hole-free position outside every range resolves to None.
        self.assertIsNone(declaration_for_position(declarations, Pos(line=2, column=1)))

    @classmethod
    def setUpClass(cls):
        cls.config = _make_config()
        cls.server = LeanServer(config=cls.config)

    @classmethod
    def tearDownClass(cls):
        cls.server.kill()

    def setUp(self):
        WORK_DIR.mkdir(exist_ok=True)
        self._temp_files: list[Path] = []

    def tearDown(self):
        for path in self._temp_files:
            path.unlink(missing_ok=True)

    def temp_file(self, name: str) -> Path:
        path = WORK_DIR / name
        self._temp_files.append(path)
        return path

    def _run_file(self, path: Path, infotree=None):
        response = self.server.run(
            FileCommand(path=str(path.resolve()), declarations=True, infotree=infotree)
        )
        self.assertFalse(hasattr(response, "message"), msg=str(response))
        self.assertFalse(response.has_errors(), msg=str(response.messages))
        return response

    def test_fixtures_compile_from_command_line(self):
        lean = shutil.which("lean")
        if lean is None:
            self.skipTest("`lean` is not available on PATH")
        for fixture in (GAP_TRACKING_FILE, MACRO_GAP_FILE):
            result = subprocess.run(
                [lean, str(fixture)], capture_output=True, text=True, cwd=FIXTURE_DIR
            )
            # Warnings (sorry / unused variable) are expected, but no errors.
            self.assertEqual(result.returncode, 0, msg=result.stderr + result.stdout)

    def test_two_short_declarations_on_same_line(self):
        response = self._run_file(GAP_TRACKING_FILE)
        names = {decl.full_name for decl in response.declarations}
        self.assertIn("short_a", names)
        self.assertIn("short_b", names)
        short_a = next(decl for decl in response.declarations if decl.full_name == "short_a")
        short_b = next(decl for decl in response.declarations if decl.full_name == "short_b")
        # Both declarations live on the same line but have disjoint ranges.
        self.assertEqual(short_a.range.start.line, short_b.range.start.line)
        self.assertLessEqual(short_a.range.finish.column, short_b.range.start.column)

    def test_notation_expansion_two_obligations_share_position(self):
        response = self._run_file(GAP_TRACKING_FILE)
        shared_start = Pos(line=13, column=110)
        shared_end = Pos(line=13, column=115)
        locations = response.locate_gap(shared_start, shared_end)
        # One outer notation expansion (`<;>`) creates two obligations at one spot.
        self.assertEqual(len(locations), 2)
        self.assertTrue(all(isinstance(loc, GapLocation) for loc in locations))
        self.assertTrue(all(loc.declaration == "short_b" for loc in locations))
        self.assertTrue(all(loc.ambiguous for loc in locations))
        # The two goals are distinguishable through their proof states.
        self.assertEqual(len({loc.proof_state for loc in locations}), 2)

    def test_locate_returns_owner_and_position(self):
        response = self._run_file(GAP_TRACKING_FILE)
        locations = response.gaps()
        by_name = {}
        for loc in locations:
            by_name.setdefault(loc.declaration, []).append(loc)
        self.assertIn("thm_αβ", by_name)  # non-ASCII name still localized
        repeat_1 = by_name["repeat_1"]
        self.assertEqual(len(repeat_1), 1)
        self.assertFalse(repeat_1[0].ambiguous)
        owner_range = next(
            decl.range for decl in response.declarations if decl.full_name == "repeat_1"
        )
        self.assertEqual(repeat_1[0].declaration_range, owner_range)

    def test_control_comment_does_not_jump_to_a_hole(self):
        response = self._run_file(GAP_TRACKING_FILE)
        # The control comment on line 16 mentions `sorry` but generates no goal.
        comment_locations = response.locate_gap(Pos(line=16, column=1), Pos(line=16, column=60))
        self.assertEqual(comment_locations, [])
        # A real hole exists elsewhere; the comment query must not resolve to it.
        self.assertTrue(any(loc.declaration == "short_b" for loc in response.gaps()))

    def test_warning_list_is_retained(self):
        response = self._run_file(GAP_TRACKING_FILE)
        warnings = response.get_warnings()
        # Full-file warning list stays available alongside gap localization.
        sorry_warnings = [w for w in warnings if "sorry" in w.data]
        unused_warnings = [w for w in warnings if "not explicitly referenced" in w.data]
        self.assertGreaterEqual(len(sorry_warnings), 6)
        self.assertEqual(len(unused_warnings), 1)
        self.assertEqual(unused_warnings[0].start_pos.line, 21)

    def test_region_query_only_touches_one_block(self):
        response = self._run_file(GAP_TRACKING_FILE)
        region = Range(
            synthetic=False, start=Pos(line=27, column=0), finish=Pos(line=27, column=46)
        )
        locations = response.gaps(region=region)
        self.assertEqual([loc.declaration for loc in locations], ["repeat_2"])
        # The other repeated blocks are untouched.
        self.assertEqual(len(response.gaps()), 7)

    def test_region_query_keeps_ambiguity_information(self):
        response = self._run_file(GAP_TRACKING_FILE)
        # A region that contains only the shared `<;>` position of short_b.
        region = Range(
            synthetic=False, start=Pos(line=13, column=100), finish=Pos(line=13, column=115)
        )
        locations = response.gaps(region=region)
        self.assertEqual(len(locations), 2)
        self.assertTrue(all(loc.ambiguous for loc in locations))
        self.assertTrue(all(loc.declaration == "short_b" for loc in locations))

    def test_macro_goal_has_no_independent_range(self):
        response = self._run_file(MACRO_GAP_FILE, infotree="full")
        macro_locations = response.locate_gap(Pos(line=12, column=36), Pos(line=12, column=47))
        # Two macro-generated goals collapse onto the macro invocation range.
        self.assertEqual(len(macro_locations), 2)
        self.assertTrue(all(loc.declaration == "macro_pair" for loc in macro_locations))
        self.assertTrue(all(loc.ambiguous for loc in macro_locations))
        self.assertTrue(all(loc.synthetic for loc in macro_locations))
        # The directly written hole keeps an independently editable range.
        plain = response.locate_gap(Pos(line=15, column=32), Pos(line=15, column=37))
        self.assertEqual(len(plain), 1)
        self.assertFalse(plain[0].synthetic)
        # The mirrored control comment never resolves to the macro hole.
        self.assertEqual(
            response.locate_gap(Pos(line=18, column=36), Pos(line=18, column=47)), []
        )

    def test_crlf_and_unicode_rename_keep_positions(self):
        response_lf = self._run_file(MACRO_GAP_FILE, infotree="full")
        crlf_path = self.temp_file("macro_gap_crlf.lean")
        text = MACRO_GAP_FILE.read_text(encoding="utf-8")
        # Also rename a declaration to a non-ASCII name.
        text = text.replace("theorem plain_hole", "theorem trou_α")
        crlf_path.write_bytes(text.replace("\n", "\r\n").encode("utf-8"))
        response_crlf = self._run_file(crlf_path, infotree="full")

        lf_macro = response_lf.locate_gap(Pos(line=12, column=36), Pos(line=12, column=47))
        crlf_macro = response_crlf.locate_gap(Pos(line=12, column=36), Pos(line=12, column=47))
        self.assertEqual(
            [(loc.start_pos, loc.end_pos) for loc in lf_macro],
            [(loc.start_pos, loc.end_pos) for loc in crlf_macro],
        )
        renamed = [loc for loc in response_crlf.gaps() if loc.declaration == "trou_α"]
        self.assertEqual(len(renamed), 1)

    def test_acceptance_fixing_one_subgoal_removes_only_that_gap(self):
        before = self._run_file(GAP_TRACKING_FILE)
        shared = (Pos(line=13, column=110), Pos(line=13, column=115))
        self.assertEqual(len(before.locate_gap(*shared)), 2)
        self.assertEqual(len(before.sorries), 7)

        patched_path = self.temp_file("patched.lean")
        text = GAP_TRACKING_FILE.read_text(encoding="utf-8")
        # Close only the left sub-goal; the right one stays a sorry.
        patched_text = text.replace("constructor <;> sorry", "constructor; rfl; sorry")
        patched_path.write_text(patched_text, encoding="utf-8", newline="\n")
        after = self._run_file(patched_path)

        # Exactly one gap disappeared; the old shared position is gone.
        self.assertEqual(len(after.sorries), 6)
        self.assertEqual(after.locate_gap(*shared), [])
        remaining_short_b = [loc for loc in after.gaps() if loc.declaration == "short_b"]
        self.assertEqual(len(remaining_short_b), 1)
        self.assertFalse(remaining_short_b[0].ambiguous)
        # The sibling declaration and its warning remain in their own state.
        self.assertIn("short_a", {decl.full_name for decl in after.declarations})
        self.assertEqual(
            len([w for w in after.get_warnings() if "not explicitly referenced" in w.data]), 1
        )
        self.assertEqual(len(after.get_warnings()), len(before.get_warnings()))


if __name__ == "__main__":
    unittest.main()
