#!/usr/bin/env python3
"""End-to-end acceptance walkthrough for ordered-table goal recovery.

The script builds two tiny Lean projects from
``examples/ordered_recovery/OrderedTable.lean``.  One project receives only an
unrelated declaration; the other receives a semantic change to the ``Sorted``
definition used by the archived obligation.  It also exercises two archives
with the same name, legacy pickle reading, and parallel named recovery.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from pantograph.recovery import (  # noqa: E402
    ArchiveStore,
    GoalRecoveryService,
    RecoveryStatus,
    ReplClient,
    RestoreSelection,
)

FIXTURE_SOURCE = REPO_ROOT / "examples" / "ordered_recovery" / "OrderedTable.lean"
FIXTURE_TOOLCHAIN = REPO_ROOT / "examples" / "ordered_recovery" / "lean-toolchain"
GOAL_NAME = "ordered_insert_sorted"
MAIN_DECLARATION = "OrderedTable.insert_sorted_goal"
LENGTH_NAME = "ordered_insert_length"
LENGTH_DECLARATION = "OrderedTable.insert_length_goal"

SORTED_PROOF_TACTIC = r"""
induction xs with
| nil =>
  simp [Sorted, insertOrdered]
| cons y ys ih =>
  cases ys with
  | nil =>
    by_cases hxy : x ≤ y
    · rw [insertOrdered, if_pos hxy]
      exact ⟨hxy, trivial⟩
    · rw [insertOrdered, if_neg hxy]
      have hyx : y ≤ x := Nat.le_of_lt (Nat.lt_of_not_ge hxy)
      exact ⟨hyx, trivial⟩
  | cons z zs =>
    have hpair : y ≤ z ∧ Sorted (z :: zs) := h
    have hyz : y ≤ z := hpair.1
    have htail : Sorted (z :: zs) := hpair.2
    by_cases hxy : x ≤ y
    · rw [insertOrdered, if_pos hxy]
      exact ⟨hxy, h⟩
    · rw [insertOrdered, if_neg hxy]
      have hyx : y ≤ x := Nat.le_of_lt (Nat.lt_of_not_ge hxy)
      by_cases hxz : x ≤ z
      · have hzins : insertOrdered x (z :: zs) = x :: z :: zs := by
          rw [insertOrdered, if_pos hxz]
        rw [hzins] at ih ⊢
        have ih' : Sorted (x :: z :: zs) := ih htail
        exact ⟨hyx, ih'⟩
      · have hzins : insertOrdered x (z :: zs) = z :: insertOrdered x zs := by
          rw [insertOrdered, if_neg hxz]
        rw [hzins] at ih ⊢
        have ih' : Sorted (z :: insertOrdered x zs) := ih htail
        exact ⟨hyz, ih'⟩
""".strip()

LENGTH_PROOF_TACTIC = r"""
induction xs with
| nil => rfl
| cons y ys ih =>
  by_cases hxy : x ≤ y
  · rw [insertOrdered, if_pos hxy]
    simp [List.length]
  · rw [insertOrdered, if_neg hxy]
    simp [List.length, ih]
""".strip()


def qualify_project_names(tactic: str) -> str:
    return (
        tactic.replace("insertOrdered", "OrderedTable.insertOrdered")
        .replace("Sorted", "OrderedTable.Sorted")
    )

UNRELATED_DECLARATION = """
def unrelated_order_lesson_note : Nat := 42

theorem unrelated_order_lesson_check : 2 + 2 = 4 := by
  rfl
"""

SORTED_OLD_CLAUSE = "  | a :: b :: rest => a ≤ b ∧ Sorted (b :: rest)"
SORTED_CHANGED_CLAUSE = "  | a :: b :: rest => b ≤ a ∧ Sorted (b :: rest)"


class DemoError(RuntimeError):
    pass


def check(condition: bool, message: str) -> None:
    if not condition:
        raise DemoError(message)
    print(f"  PASS: {message}")


def copy_project(destination: Path) -> Path:
    destination.mkdir(parents=True, exist_ok=True)
    source = destination / "OrderedTable.lean"
    shutil.copyfile(FIXTURE_SOURCE, source)
    shutil.copyfile(FIXTURE_TOOLCHAIN, destination / "lean-toolchain")
    return source


def run_lean_check(source: Path) -> subprocess.CompletedProcess[str]:
    lean = shutil.which("lean")
    check(lean is not None, "lean executable is available on PATH")
    assert lean is not None
    environment = os.environ.copy()
    lean_bin = str(Path(lean).parent)
    environment["PATH"] = lean_bin + os.pathsep + environment.get("PATH", "")
    environment["PYTHONUTF8"] = "1"
    return subprocess.run(
        [lean, str(source)],
        cwd=str(source.parent),
        text=True,
        capture_output=True,
        timeout=180,
        env=environment,
        check=False,
    )


def fill_proof(source_text: str, declaration: str, proof_tactic: str) -> str:
    marker = f"theorem {declaration.split('.')[-1]} "
    start = source_text.index(marker)
    by_index = source_text.index(":=", start)
    sorry_index = source_text.index("sorry", by_index)
    line_end = source_text.index("\n", sorry_index)
    indented_proof = "\n".join(("  " + line if line.strip() else line) for line in proof_tactic.splitlines())
    return source_text[:sorry_index] + indented_proof + source_text[line_end:]


def archive_named_goals(project: Path, store: ArchiveStore) -> dict[str, Any]:
    service = GoalRecoveryService(store)
    source = project / "OrderedTable.lean"
    receipts: dict[str, Any] = {}
    with ReplClient(project) as backend:
        backend.process_source(source)
        main_info = backend.inspect(MAIN_DECLARATION)
        check(not main_info.get("error"), f"inspect {MAIN_DECLARATION}")
        main_start = backend.start_goal(main_info["type"]["pp"])
        main_state_id = int(main_start["stateId"])
        receipts["main_initial"] = service.archive(
            name=GOAL_NAME,
            state=main_state_id,
            target_declaration=MAIN_DECLARATION,
            source_file=source,
            backend=backend,
            project_root=project,
            metadata={"stage": "initial"},
        )

        introduced = backend.tactic(main_state_id, "intros x xs h")
        check("nextStateId" in introduced, "introduce main goal binders for second archive")
        main_later_id = int(introduced["nextStateId"])
        receipts["main_introduced"] = service.archive(
            name=GOAL_NAME,
            state=main_later_id,
            target_declaration=MAIN_DECLARATION,
            source_file=source,
            backend=backend,
            project_root=project,
            metadata={"stage": "introduced"},
        )

        length_info = backend.inspect(LENGTH_DECLARATION)
        check(not length_info.get("error"), f"inspect {LENGTH_DECLARATION}")
        length_start = backend.start_goal(length_info["type"]["pp"])
        receipts["length"] = service.archive(
            name=LENGTH_NAME,
            state=int(length_start["stateId"]),
            target_declaration=LENGTH_DECLARATION,
            source_file=source,
            backend=backend,
            project_root=project,
            metadata={"stage": "initial"},
        )
    return receipts


def run_cli_verify(store: ArchiveStore, record_id: str, project: Path) -> dict[str, Any]:
    environment = os.environ.copy()
    environment["PYTHONPATH"] = str(REPO_ROOT) + os.pathsep + environment.get("PYTHONPATH", "")
    environment["PYTHONUTF8"] = "1"
    process = subprocess.run(
        [
            sys.executable,
            "-B",
            "-m",
            "pantograph.recovery",
            "verify",
            "--store",
            str(store.root),
            "--record-id",
            record_id,
            "--project",
            str(project),
        ],
        cwd=str(REPO_ROOT),
        text=True,
        capture_output=True,
        timeout=180,
        env=environment,
        check=False,
    )
    if process.returncode not in (0, 2):
        raise DemoError(f"CLI verify failed with {process.returncode}: {process.stdout}\n{process.stderr}")
    return json.loads(process.stdout)


def run_unrelated_phase(work: Path) -> None:
    print("\n[1/3] Unrelated declaration change")
    project = work / "project-unrelated"
    source = copy_project(project)
    store = ArchiveStore(project / ".goal-archives")
    receipts = archive_named_goals(project, store)
    first_id = receipts["main_initial"].record_id
    second_id = receipts["main_introduced"].record_id
    length_id = receipts["length"].record_id

    with source.open("a", encoding="utf-8") as handle:
        source.write_text(
            source.read_text(encoding="utf-8") + UNRELATED_DECLARATION,
            encoding="utf-8",
            newline="\n",
        )

    service = GoalRecoveryService(store)
    with ReplClient(project) as backend:
        first = service.restore(record_id=first_id, backend=backend)
        check(first.status == RecoveryStatus.VERIFIED, f"first record verified after unrelated edit: {first.report.reasons}")
        check(first.local_state_id == 0, "first record gets a fresh process-local state id 0")
        check(bool(first.goals) and not first.goals[0].get("vars"), "first record restores the unintroduced obligation")

    with ReplClient(project) as backend:
        backend.process_source(source)
        second = service.restore(
            record_id=second_id,
            backend=backend,
            prepare_sources=False,
        )
        check(second.status == RecoveryStatus.VERIFIED, f"second record verified after unrelated edit: {second.report.reasons}")
        check(second.local_state_id == 0, "second record independently reuses local state id 0 in a new process")
        check(len(second.goals[0].get("vars", [])) == 3, "second record restores the introduced state")
        tactic_result = backend.tactic(second.local_state_id, qualify_project_names(SORTED_PROOF_TACTIC))
        check("nextStateId" in tactic_result, f"Pantograph accepts completed ordered insertion proof: {tactic_result}")
        next_state_id = int(tactic_result["nextStateId"])
        root = backend.print_root(next_state_id)
        check(not root.get("error") and bool(root.get("root")), "recovered proof has a closed root term")
        check(not root.get("rootHasSorry"), "recovered root contains no sorry")

        length = service.restore(
            record_id=length_id,
            backend=backend,
            prepare_sources=False,
        )
        check(length.status == RecoveryStatus.VERIFIED, "length target verifies in the same prepared process")
        length_result = backend.tactic(length.local_state_id, "intros x xs")
        length_result = backend.tactic(int(length_result["nextStateId"]), qualify_project_names(LENGTH_PROOF_TACTIC))
        check("nextStateId" in length_result, "parallel fixture length proof completes through Pantograph")

    legacy_path = work / "legacy-goal.pickle"
    shutil.copyfile(receipts["main_initial"].native_path, legacy_path)
    with ReplClient(project) as backend:
        legacy = service.restore_legacy(legacy_path, backend=backend)
        check(legacy.status == RecoveryStatus.UNVERIFIED, "legacy pickle is readable but explicitly unverified")
        check(bool(legacy.goals), "legacy restricted reading still returns the opened goal")

    completed_source = project / "OrderedTable.completed.lean"
    completed_text = source.read_text(encoding="utf-8")
    completed_text = fill_proof(completed_text, MAIN_DECLARATION, SORTED_PROOF_TACTIC)
    completed_text = fill_proof(completed_text, LENGTH_DECLARATION, LENGTH_PROOF_TACTIC)
    completed_source.write_text(completed_text, encoding="utf-8")
    lean_result = run_lean_check(completed_source)
    check(lean_result.returncode == 0, f"independent Lean 4 check passes after completion:\n{lean_result.stdout}\n{lean_result.stderr}")

    cli_result = run_cli_verify(store, second_id, project)
    check(cli_result["status"] == RecoveryStatus.VERIFIED.value, "CLI reports verified for the later same-name record")
    check(cli_result["record_id"] == second_id, "CLI identifies the exact second archive record")

    parallel = service.restore_many(
        [RestoreSelection(record_id=first_id), RestoreSelection(record_id=length_id)],
        max_workers=2,
    )
    check(len(parallel) == 2, "parallel recovery returns both named goals")
    by_record = {item["record_id"]: item for item in parallel}
    check(
        by_record[first_id]["status"] == RecoveryStatus.VERIFIED.value
        and by_record[length_id]["status"] == RecoveryStatus.VERIFIED.value,
        "both parallel goals verify",
    )
    check(
        by_record[first_id]["local_state_id"] == 0 and by_record[length_id]["local_state_id"] == 0,
        "separate processes reuse local ids without cross-wiring",
    )
    check(
        "∀ (x : Nat)" in by_record[first_id]["goals"][0]["target_pp"]
        and "length" in by_record[length_id]["goals"][0]["target_pp"],
        "parallel results retain their distinct goal obligations",
    )
    cache_stats = store.cache.stats()
    check(cache_stats["unique_files"] == 1, f"shared cache keeps one source file copy: {cache_stats}")
    print(f"  INFO dependency cache: {json.dumps(cache_stats, ensure_ascii=False, sort_keys=True)}")
    print(f"  INFO records: {first_id} (initial), {second_id} (introduced), {length_id} (length)")


def run_changed_phase(work: Path) -> None:
    print("\n[2/3] Participating definition changed")
    project = work / "project-changed"
    source = copy_project(project)
    store = ArchiveStore(project / ".goal-archives")
    receipts = archive_named_goals(project, store)
    main_id = receipts["main_initial"].record_id

    original = source.read_text(encoding="utf-8")
    check(SORTED_OLD_CLAUSE in original, "initial Sorted clause is present")
    changed = original.replace(SORTED_OLD_CLAUSE, SORTED_CHANGED_CLAUSE, 1)
    check(changed != original and SORTED_CHANGED_CLAUSE in changed, "participating Sorted definition is modified")
    source.write_text(changed, encoding="utf-8", newline="\n")

    lean_result = run_lean_check(source)
    check(lean_result.returncode == 0, f"modified project still elaborates (change is semantic, not syntax): {lean_result.stderr}")

    cli_result = run_cli_verify(store, main_id, project)
    check(cli_result["status"] == RecoveryStatus.MISMATCH.value, f"recovery detects changed obligation: {cli_result['report']['reasons']}")
    changed_names = {item["name"] for item in cli_result["report"]["changed_declarations"]}
    check("OrderedTable.Sorted" in changed_names, f"changed dependency is attributed to OrderedTable.Sorted: {sorted(changed_names)}")
    check(cli_result["record_id"] == main_id, "mismatch is tied to the requested record identity")
    print("  EXPECTED_EXIT=2 status=mismatch")
    print(f"  INFO changed declarations: {json.dumps(cli_result['report']['changed_declarations'], ensure_ascii=False)}")


def run_legacy_phase(work: Path) -> None:
    print("\n[3/3] Legacy unattested record")
    legacy = work / "legacy-only.pickle"
    project = work / "project-legacy"
    source = copy_project(project)
    with ReplClient(project) as backend:
        backend.process_source(source)
        info = backend.inspect(MAIN_DECLARATION)
        state = backend.start_goal(info["type"]["pp"])
        saved = backend.save_goal(int(state["stateId"]), legacy)
        check(not saved.get("error"), "native Pantograph goal record is written without sidecar")
        service = GoalRecoveryService(ArchiveStore(project / ".goal-archives"))
        result = service.restore_legacy(legacy, backend=backend)
        check(result.status == RecoveryStatus.UNVERIFIED, "legacy reading returns unverified")
        check(result.report.legacy and bool(result.goals), "legacy result is marked as restricted")
    print("  INFO legacy status=unverified; no equality claim is made")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work-dir", type=Path, default=REPO_ROOT / ".ordered-recovery-run")
    parser.add_argument("--keep", action="store_true", help="keep the generated work directory")
    args = parser.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    work = args.work_dir.resolve()
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    try:
        run_unrelated_phase(work)
        run_changed_phase(work)
        run_legacy_phase(work)
        print("\nORDERED_RECOVERY_DEMO_OK")
        print(f"Work directory: {work}")
        return 0
    except Exception as exc:
        print(f"\nORDERED_RECOVERY_DEMO_FAILED: {type(exc).__name__}: {exc}", file=sys.stderr)
        print(f"Work directory retained for inspection: {work}", file=sys.stderr)
        return 1
    finally:
        if args.keep:
            print(f"Work directory kept: {work}")


if __name__ == "__main__":
    raise SystemExit(main())
