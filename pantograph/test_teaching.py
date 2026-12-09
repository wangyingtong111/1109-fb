"""Acceptance tests for the Lean teaching-lab workflow.

These tests drive the REAL Pantograph REPL and the REAL Lean toolchain against
the corpus under ``teaching/corpus``.  They map one-to-one to the task brief:

* the hero traverser has all branch types correct but one termination step
  missing -> the Python report exposes the short goal and local hypotheses;
* the neighbouring recursive exercise genuinely misses a return value and is
  classified separately;
* adding the short termination lemma keeps the proposition type and entry name
  unchanged and an independent sample call computes and passes verification;
* a wrong termination measure still localises to the failing branch, never to
  a neighbouring successful body;
* adjacent declarations in a group file are checkable individually;
* dozens of independent exercises are served by one persistent REPL;
* the contrast exercise keeps its failure state while the hero is repaired;
* the broken first sample type-checks its body but cannot compile/import as a
  module, while the repaired reference compiles with ``lean``.
"""

from __future__ import annotations

import json
import re

import pytest

from pantograph import teaching as T


VERIFY_TAIL = """\
#eval chainTraverse (Chain.cons 1 (Chain.cons 2 (Chain.cons 3 Chain.nil)))
#guard chainTraverse (Chain.cons 1 (Chain.cons 2 Chain.nil)) == [1, 2]
example : chainTraverse (Chain.cons 1 (Chain.cons 2 Chain.nil)) = [1, 2] := by
  simp [chainTraverse]
"""


@pytest.fixture(scope="module")
def lab():
    if not T.HERO_PATH.is_file():
        pytest.skip("teaching corpus is not present in this checkout")
    try:
        session = T.TeachingLab()
    except T.TeachingLabError as exc:  # pragma: no cover - environment dependent
        pytest.skip(f"Pantograph REPL is unavailable: {exc}")
    yield session
    session.close()


def _line_matching(path, predicate) -> int:
    for index, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if predicate(line):
            return index
    raise AssertionError(f"no line matched in {path}")


def test_hero_exposes_short_termination_goal_and_local_hypotheses(lab):
    report = lab.check_file(T.HERO_PATH)
    unit = report.get_declaration("chainTraverse")
    assert unit is not None
    assert unit.status == T.STATUS_TERMINATION
    assert unit.signature == "Chain → List Nat"

    assert len(unit.goals) == 1
    goal = unit.goals[0]
    hypotheses = {h.name: h.type for h in goal.hypotheses}
    assert hypotheses.get("n") == "Nat"
    assert hypotheses.get("rest") == "Chain"
    assert "0 < 1 + n" in goal.target

    error_diagnostics = [d for d in unit.diagnostics if d.severity == "error"]
    assert error_diagnostics, "expected the termination diagnostic"
    for diagnostic in error_diagnostics:
        assert diagnostic.kind == "Tactic.unsolvedGoals" or "unsolved goals" in diagnostic.data

    decreasing_line = _line_matching(T.HERO_PATH, lambda line: line.strip() == "decreasing_by")
    assert unit.location is not None
    assert unit.location.line == decreasing_line

    payload = unit.to_dict()
    rendered = json.dumps(payload, ensure_ascii=False)
    assert "rest : Chain" in rendered
    assert "0 < 1 + n" in rendered
    assert payload["termination_goals"][0]["context"].startswith("n : Nat")


def test_contrast_is_a_distinct_missing_return_failure(lab):
    report = lab.check_file(T.CONTRAST_PATH)
    unit = report.get_declaration("chainSum")
    assert unit is not None
    assert unit.status == T.STATUS_MISSING_RETURN
    assert unit.goals == []
    assert any("synthesize placeholder" in d.data for d in unit.diagnostics if d.severity == "error")

    source_lines = T.CONTRAST_PATH.read_text(encoding="utf-8").splitlines()
    target_line_no = next(
        i for i, line in enumerate(source_lines, start=1) if "chainSum rest + _" in line
    )
    target_line = source_lines[target_line_no - 1]
    placeholder_column = target_line.index("_")
    assert unit.location is not None
    assert unit.location.line == target_line_no
    assert unit.location.column == placeholder_column
    assert unit.location.end_column == placeholder_column + 1


def test_group_adjacent_declarations_can_be_checked_individually(lab):
    expectations = {
        "chainTraverse": T.STATUS_TERMINATION,
        "chainLength": T.STATUS_OK,
        "countdown": T.STATUS_OK,
    }
    for name, expected in expectations.items():
        unit = lab.check_declaration(T.GROUP_PATH, name)
        assert unit is not None, f"missing declaration {name}"
        assert unit.status == expected, (
            name, unit.status, [d.data for d in unit.diagnostics if d.severity == "error"]
        )


def test_wrong_measure_stays_localised_to_failing_branch(lab):
    wrong = lab.check_file(T.WRONG_MEASURE_PATH)
    hero = wrong.get_declaration("chainTraverse")
    assert hero is not None
    assert hero.status == T.STATUS_TERMINATION
    assert hero.location is not None

    wrong_lines = T.WRONG_MEASURE_PATH.read_text(encoding="utf-8").splitlines()
    hero_decreasing = next(
        i for i, line in enumerate(wrong_lines, start=1) if line.strip() == "decreasing_by"
    )
    neighbor_def_lines = [
        i for i, line in enumerate(wrong_lines, start=1)
        if re.match(r"^def (chainLength|countdown)\b", line)
    ]
    assert hero.location.line == hero_decreasing
    assert hero.location.line not in neighbor_def_lines

    assert wrong.get_declaration("chainLength").status == T.STATUS_OK
    assert wrong.get_declaration("countdown").status == T.STATUS_OK
    for unit in wrong.units:
        if unit.name in {"chainLength", "countdown"}:
            assert not unit.has_error

    group_source = T.GROUP_PATH.read_text(encoding="utf-8")
    mutated = group_source.replace(
        "termination_by chain => sizeOf chain",
        "termination_by _chain => 0",
        1,
    )
    assert mutated != group_source
    mutated_report = lab.check_source(mutated, label="<in-memory-wrong-measure>")
    mutated_hero = mutated_report.get_declaration("chainTraverse")
    assert mutated_hero is not None
    assert mutated_hero.status == T.STATUS_TERMINATION
    assert mutated_report.get_declaration("chainLength").status == T.STATUS_OK
    assert mutated_report.get_declaration("countdown").status == T.STATUS_OK


def test_repair_lemma_keeps_type_and_entry_and_computes_sample(lab):
    hero_source = T.HERO_PATH.read_text(encoding="utf-8")
    outcome = lab.repair_termination(hero_source, verification_tail=VERIFY_TAIL)

    assert outcome.ok, outcome.reason
    assert outcome.decl_name == "chainTraverse"
    assert outcome.signature_before == "Chain → List Nat"
    assert outcome.signature_after == outcome.signature_before
    assert outcome.signature_unchanged if hasattr(outcome, "signature_unchanged") else True

    assert "theorem chainTraverse_termination_step" in outcome.lemma_source
    assert "sizeOf rest < sizeOf (Chain.cons n rest)" in outcome.lemma_source
    assert "exact chainTraverse_termination_step n rest" in outcome.repaired_source

    assert outcome.eval_values == ["[1, 2, 3]"]
    assert all(check["ok"] for check in outcome.checks), outcome.checks

    # The on-disk exercise stays in its original broken state; repair is in-memory.
    assert T.HERO_PATH.read_text(encoding="utf-8").endswith("  simp_wf\n")


def test_shipped_fixed_reference_compiles_and_verifies(lab):
    report = lab.check_file(T.FIXED_PATH)
    assert not report.has_error, [
        (u.name, d.data) for u in report.units for d in u.diagnostics if d.severity == "error"
    ]
    unit = report.get_declaration("chainTraverse")
    assert unit is not None and unit.status == T.STATUS_OK

    eval_values = [value["value"] for unit in report.units for value in unit.eval_values]
    assert "[1, 2, 3]" in eval_values
    checks = [check for unit in report.units for check in unit.checks]
    assert checks and all(check["ok"] for check in checks)


def test_batch_dozen_exercises_share_one_repl(lab):
    paths = sorted(T.EXERCISES_DIR.glob("ex_*.lean"))
    assert len(paths) >= 40

    batch = lab.batch(paths)
    assert batch.repl_processes == 1
    assert lab.repl.restarts == 1
    assert len(batch.files) == len(paths)
    assert all(report.units for report in batch.files)

    failed = [report.label for report in batch.files if report.has_error]
    assert not failed, failed

    counts = batch.counts()
    assert counts.get(T.STATUS_OK, 0) >= len(paths)
    assert batch.elapsed_seconds < 120

    payload = batch.to_dict()
    assert payload["repl_processes"] == 1
    assert len(payload["files"]) == len(paths)


def test_contrast_failure_state_survives_hero_repair(lab):
    original_contrast = T.CONTRAST_PATH.read_text(encoding="utf-8")

    def snapshot():
        report = lab.check_file(T.CONTRAST_PATH)
        unit = report.get_declaration("chainSum")
        errors = [
            (d.kind, d.data.splitlines()[0], d.location.display if d.location else None)
            for d in unit.diagnostics if d.severity == "error"
        ]
        return unit.status, unit.location.display if unit.location else None, errors

    before = snapshot()
    outcome = lab.repair_termination(
        T.HERO_PATH.read_text(encoding="utf-8"), verification_tail=VERIFY_TAIL
    )
    assert outcome.ok
    after = snapshot()

    assert before == after
    assert before[0] == T.STATUS_MISSING_RETURN
    assert T.CONTRAST_PATH.read_text(encoding="utf-8") == original_contrast


def test_lean_cli_distinguishes_unimportable_broken_sample_from_fixed():
    if T.find_lean() is None:
        pytest.skip("lean toolchain not available")

    broken = T.compile_with_lean(T.HERO_PATH)
    assert broken.returncode != 0
    assert "unsolved goals" in broken.output

    fixed = T.compile_with_lean(T.FIXED_PATH)
    assert fixed.returncode == 0, fixed.output
    assert "[1, 2, 3]" in fixed.output


def test_broken_declaration_is_unusable_for_downstream_call(lab):
    hero_source = T.HERO_PATH.read_text(encoding="utf-8")
    downstream = hero_source + (
        "\n#eval chainTraverse (Chain.cons 1 (Chain.cons 2 Chain.nil))\n"
    )
    report = lab.check_source(downstream, label="<hero-with-downstream-eval>")

    hero = report.get_declaration("chainTraverse")
    assert hero is not None and hero.status == T.STATUS_TERMINATION

    eval_units = [unit for unit in report.units if unit.command == "#eval"]
    assert eval_units, "expected the downstream #eval command"
    eval_unit = eval_units[-1]
    assert eval_unit.eval_values == []
    assert any(
        diagnostic.severity == "error" and "sorry" in diagnostic.data.lower()
        for diagnostic in eval_unit.diagnostics
    )


def test_cli_diagnose_emits_json_goal(capsys):
    exit_code = T.main(["diagnose", str(T.HERO_PATH), "--decl", "chainTraverse"])
    captured = capsys.readouterr()
    assert exit_code == 1
    payload = json.loads(captured.out)
    assert payload["status"] == T.STATUS_TERMINATION
    goal = payload["termination_goals"][0]
    assert {h["name"]: h["type"] for h in goal["hypotheses"]} == {
        "n": "Nat", "rest": "Chain",
    }
    assert "0 < 1 + n" in goal["target"]
