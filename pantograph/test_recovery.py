from __future__ import annotations

import shutil
import uuid
from pathlib import Path

import pytest

from pantograph.recovery import (
    AmbiguousArchiveError,
    ArchiveStore,
    GoalRecoveryService,
    RecoveryStatus,
    ReplClient,
    RestoreSelection,
    SharedFileCache,
    extract_position_slice,
)


REPO_ROOT = Path(__file__).resolve().parents[1]
FIXTURE_SOURCE = REPO_ROOT / "examples" / "ordered_recovery" / "OrderedTable.lean"
WORK_ROOT = REPO_ROOT / ".recovery-test-work"
MAIN_DECLARATION = "OrderedTable.insert_sorted_goal"
LENGTH_DECLARATION = "OrderedTable.insert_length_goal"
GOAL_NAME = "ordered_insert_sorted"
LENGTH_NAME = "ordered_insert_length"

pytestmark = pytest.mark.skipif(shutil.which("lean") is None, reason="Lean 4 toolchain is required")


@pytest.fixture
def work_dir() -> Path:
    WORK_ROOT.mkdir(parents=True, exist_ok=True)
    path = WORK_ROOT / f"case-{uuid.uuid4().hex[:12]}"
    path.mkdir(parents=True)
    try:
        yield path
    finally:
        shutil.rmtree(path, ignore_errors=True)


def test_shared_cache_keeps_one_copy_and_refreshes_changed_file(work_dir: Path):
    source = work_dir / "OrderedTable.lean"
    source.write_text("def first : Nat := 1\n", encoding="utf-8", newline="\n")
    cache = SharedFileCache()
    first = cache.read_bytes(source)
    assert cache.stats()["unique_files"] == 1

    source.write_text("def second : Nat := 22\n", encoding="utf-8", newline="\n")
    second = cache.read_bytes(source)
    assert first != second
    stats = cache.stats()
    assert stats["unique_files"] == 1
    assert stats["bytes_resident"] == len(second)
    assert cache.read_bytes(source) == second


def test_position_slice_normalizes_crlf():
    text = "def Value : Prop := True\r\n  | ok => True\r\n"
    slice_text = extract_position_slice(
        text,
        {"line": 1, "column": 0},
        {"line": 2, "column": 10},
    )
    assert slice_text is not None
    assert "\r" not in slice_text
    assert slice_text.startswith("def Value")


def copy_fixture_project(destination: Path) -> Path:
    destination.mkdir(parents=True, exist_ok=True)
    source = destination / "OrderedTable.lean"
    shutil.copyfile(FIXTURE_SOURCE, source)
    shutil.copyfile(FIXTURE_SOURCE.parent / "lean-toolchain", destination / "lean-toolchain")
    return source


def archive_two_same_name_records(project: Path, store: ArchiveStore):
    service = GoalRecoveryService(store)
    source = project / "OrderedTable.lean"
    with ReplClient(project) as backend:
        backend.process_source(source)
        main_info = backend.inspect(MAIN_DECLARATION)
        assert not main_info.get("error"), main_info
        started = backend.start_goal(main_info["type"]["pp"])
        initial_id = int(started["stateId"])
        initial = service.archive(
            name=GOAL_NAME,
            state=initial_id,
            target_declaration=MAIN_DECLARATION,
            source_file=source,
            backend=backend,
            project_root=project,
            metadata={"stage": "initial"},
        )

        introduced = backend.tactic(initial_id, "intros x xs h")
        assert "nextStateId" in introduced, introduced
        later_id = int(introduced["nextStateId"])
        later = service.archive(
            name=GOAL_NAME,
            state=later_id,
            target_declaration=MAIN_DECLARATION,
            source_file=source,
            backend=backend,
            project_root=project,
            metadata={"stage": "introduced"},
        )

        length_info = backend.inspect(LENGTH_DECLARATION)
        assert not length_info.get("error"), length_info
        length_started = backend.start_goal(length_info["type"]["pp"])
        length = service.archive(
            name=LENGTH_NAME,
            state=int(length_started["stateId"]),
            target_declaration=LENGTH_DECLARATION,
            source_file=source,
            backend=backend,
            project_root=project,
        )
    return initial, later, length


def test_same_name_records_restore_distinct_states_with_reused_local_ids(work_dir: Path):
    project = work_dir / "same-name"
    copy_fixture_project(project)
    store = ArchiveStore(work_dir / "archives")
    initial, later, _length = archive_two_same_name_records(project, store)

    assert initial.record_id != later.record_id
    assert len(store.list_records(GOAL_NAME)) == 2
    with pytest.raises(AmbiguousArchiveError):
        store.resolve(name=GOAL_NAME)

    service = GoalRecoveryService(store)
    first = service.restore(record_id=initial.record_id)
    try:
        assert first.status == RecoveryStatus.VERIFIED, first.report.to_dict()
        assert first.local_state_id == 0
        assert len(first.goals) == 1
        assert first.goals[0]["vars"] == []
        assert "∀ (x : Nat)" in first.goals[0]["target"]["pp"]
    finally:
        first.close()

    second = service.restore(record_id=later.record_id)
    try:
        assert second.status == RecoveryStatus.VERIFIED, second.report.to_dict()
        assert second.local_state_id == 0
        assert len(second.goals[0]["vars"]) == 3
        assert [variable["userName"] for variable in second.goals[0]["vars"]] == ["x", "xs", "h"]
        assert "OrderedTable.Sorted" in second.goals[0]["target"]["pp"]
    finally:
        second.close()


def test_unrelated_declaration_change_still_verifies(work_dir: Path):
    project = work_dir / "unrelated"
    source = copy_fixture_project(project)
    store = ArchiveStore(project / ".archives")
    initial, _later, _length = archive_two_same_name_records(project, store)

    source.write_text(
        source.read_text(encoding="utf-8")
        + "\ndef unrelated_lesson : Nat := 7\n\ntheorem unrelated_check : 1 + 1 = 2 := rfl\n",
        encoding="utf-8",
        newline="\n",
    )

    service = GoalRecoveryService(store)
    result = service.restore(record_id=initial.record_id)
    try:
        assert result.status == RecoveryStatus.VERIFIED, result.report.to_dict()
        assert result.report.changed_declarations == []
        assert result.report.compared_declarations >= 3
        assert store.cache.stats()["unique_files"] == 1
    finally:
        result.close()


def test_participating_definition_change_is_mismatch_in_same_process_cache(work_dir: Path):
    project = work_dir / "changed"
    source = copy_fixture_project(project)
    store = ArchiveStore(project / ".archives")
    initial, _later, _length = archive_two_same_name_records(project, store)

    original = source.read_text(encoding="utf-8")
    changed = original.replace(
        "  | a :: b :: rest => a ≤ b ∧ Sorted (b :: rest)",
        "  | a :: b :: rest => b ≤ a ∧ Sorted (b :: rest)",
        1,
    )
    assert changed != original
    source.write_text(changed, encoding="utf-8", newline="\n")

    service = GoalRecoveryService(store)
    result = service.restore(record_id=initial.record_id)
    try:
        assert result.status == RecoveryStatus.MISMATCH
        changed_names = {item["name"] for item in result.report.changed_declarations}
        assert "OrderedTable.Sorted" in changed_names
        assert result.local_state_id is not None
    finally:
        result.close()


def test_legacy_pickle_is_readable_but_unverified(work_dir: Path):
    project = work_dir / "legacy"
    source = copy_fixture_project(project)
    legacy_path = work_dir / "legacy-goal.pickle"
    service = GoalRecoveryService(ArchiveStore(work_dir / "unused-store"))

    with ReplClient(project) as backend:
        backend.process_source(source)
        info = backend.inspect(MAIN_DECLARATION)
        started = backend.start_goal(info["type"]["pp"])
        saved = backend.save_goal(int(started["stateId"]), legacy_path)
        assert not saved.get("error"), saved

    with ReplClient(project) as backend:
        result = service.restore_legacy(legacy_path, backend=backend)
        try:
            assert result.status == RecoveryStatus.UNVERIFIED
            assert result.report.legacy is True
            assert result.goals
            assert result.local_state_id == 0
        finally:
            result.close()


def test_parallel_named_recoveries_do_not_share_local_ids(work_dir: Path):
    project = work_dir / "parallel"
    copy_fixture_project(project)
    store = ArchiveStore(work_dir / "parallel-archives")
    initial, _later, length = archive_two_same_name_records(project, store)
    service = GoalRecoveryService(store)

    results = service.restore_many(
        [
            RestoreSelection(record_id=initial.record_id),
            RestoreSelection(record_id=length.record_id),
        ],
        max_workers=2,
    )

    assert len(results) == 2
    by_record = {item["record_id"]: item for item in results}
    assert set(by_record) == {initial.record_id, length.record_id}
    assert all(item["status"] == RecoveryStatus.VERIFIED.value for item in results)
    assert [item["local_state_id"] for item in results] == [0, 0]
    assert "∀ (x : Nat)" in by_record[initial.record_id]["goals"][0]["target_pp"]
    assert "length" in by_record[length.record_id]["goals"][0]["target_pp"]
    assert store.cache.stats()["unique_files"] == 1
