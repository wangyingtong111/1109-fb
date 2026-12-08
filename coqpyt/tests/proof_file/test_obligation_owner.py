"""Integration tests for declaration-scoped Program obligation queries.

These tests drive the real coq-lsp server through CoqPyt and use the
self-contained scenario fixtures in ``examples/obligation_owner`` (two tiny
Program Definitions with a local auxiliary Lemma between them).  They are
skipped when coq-lsp/coqtop/coqc are not available on PATH.
"""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

from coqpyt.coq.obligations import ObligationStatus, query_obligations
from coqpyt.coq.proof_file import ProofFile

REPO_ROOT = Path(__file__).resolve().parents[3]
FIX = REPO_ROOT / "examples" / "obligation_owner"
SAMPLE = FIX / "obligation_sample.v"
DONE = FIX / "obligation_sample_done.v"
MODIFIED = FIX / "obligation_sample_modified.v"

HAS_LSP = shutil.which("coq-lsp") is not None and shutil.which("coqtop") is not None
HAS_COQC = shutil.which("coqc") is not None

TIMEOUT = int(os.environ.get("COQPYT_TEST_TIMEOUT", "240"))


def normalize(text):
    return " ".join((text or "").split())


def open_pf(path):
    return ProofFile(str(path), timeout=TIMEOUT, use_disk_cache=True)


def statuses(records):
    return [(record.index, record.status.value) for record in records]


@pytest.mark.skipif(not HAS_LSP, reason="coq-lsp and coqtop are required")
class TestObligationOwnerRegistry:
    def test_before_sample_owner_statuses_and_reverse_query(self):
        pf = open_pf(SAMPLE)
        try:
            pf.run()
            assert pf.checked
            registry = pf.obligation_registry()

            assert registry.owner_names() == ["first_box", "second_box"]
            first = registry.for_owner("first_box")
            second = registry.for_owner("second_box")
            assert statuses(first) == [(1, "closed"), (2, "pending")]
            assert statuses(second) == [(1, "closed"), (2, "closed")]

            # Identical displayed goal text across owners must keep distinct ids.
            assert normalize(first[0].goal) == normalize(second[0].goal)
            assert first[0].stable_id != second[0].stable_id
            assert len({r.stable_id for r in registry.records}) == 4

            # Reverse query order must not swap closed/pending records.
            assert statuses(pf.obligations_for("second_box")) == [
                (1, "closed"),
                (2, "closed"),
            ]
            assert statuses(pf.obligations_for("first_box")) == [
                (1, "closed"),
                (2, "pending"),
            ]
            by_owner = pf.obligations_by_declaration()
            assert list(by_owner) == ["first_box", "second_box"]
            assert statuses(by_owner["first_box"]) == [(1, "closed"), (2, "pending")]

            assert [r.owner.name for r in pf.pending_obligations] == ["first_box"]
            assert {
                (r.owner.name, r.index) for r in pf.closed_obligations
            } == {("first_box", 1), ("second_box", 1), ("second_box", 2)}
            assert pf.unlocated_obligations == []

            # Ordinary Lemma proofs keep working and are not obligation owners.
            bridge = [p for p in pf.proofs if "first_box_bridge" in p.text]
            assert len(bridge) == 1 and bridge[0].program is None
            assert any("reflexivity" in step.text for step in bridge[0].steps)

            # Scoped queries are read-only with respect to execution state.
            taken = pf.steps_taken
            for _ in range(10):
                pf.obligations_for("first_box")
            assert pf.steps_taken == taken == len(pf.steps)
        finally:
            pf.close()

    def test_query_obligations_convenience_scope(self):
        records = query_obligations(
            str(SAMPLE),
            owner="first_box",
            timeout=TIMEOUT,
            use_disk_cache=True,
        )
        assert statuses(records) == [(1, "closed"), (2, "pending")]
        assert all(record.owner.full_name == "first_box" for record in records)

    def test_fill_then_undo_restores_same_obligation_identity(self, tmp_path):
        work = tmp_path / "work.v"
        shutil.copyfile(SAMPLE, work)
        pf = open_pf(work)
        try:
            pf.run()
            registry = pf.obligation_registry()
            target = next(r for r in registry.for_owner("first_box") if r.index == 2)
            stable_id = target.stable_id
            assert target.status == ObligationStatus.PENDING

            open_proof = next(
                p
                for p in pf.open_proofs
                if normalize(p.text).startswith("Obligation 2 of first_box")
            )
            pf.append_step(open_proof, "\n  intros; reflexivity.")
            pf.append_step(open_proof, "\nQed.")

            filled = pf.obligation_registry().get(stable_id)
            assert filled is not None and filled.status == ObligationStatus.CLOSED
            assert any(
                normalize(p.text).startswith("Obligation 2 of first_box")
                and p.program is not None
                for p in pf.proofs
            )

            pf.pop_step(open_proof)
            pf.pop_step(open_proof)
            undone = pf.obligation_registry().get(stable_id)
            assert undone is not None
            assert undone.status == ObligationStatus.PENDING
            assert undone.stable_id == stable_id
            assert any(
                normalize(p.text).startswith("Obligation 2 of first_box")
                for p in pf.open_proofs
            )
        finally:
            pf.close()

    def test_modified_definition_regenerates_obligation_identity(self):
        original = open_pf(SAMPLE)
        try:
            original.run()
            fp_first = original.obligation_registry().resolve_owner("first_box").fingerprint
            fp_second = original.obligation_registry().resolve_owner("second_box").fingerprint
        finally:
            original.close()

        modified = open_pf(MODIFIED)
        try:
            modified.run()
            registry = modified.obligation_registry()
            first = registry.for_owner("first_box")
            second = registry.for_owner("second_box")
            assert statuses(first) == [(1, "closed"), (2, "pending")]
            assert statuses(second) == [(1, "closed"), (2, "closed")]
            assert "+ 0" in normalize(first[1].goal)
            assert registry.resolve_owner("first_box").fingerprint != fp_first
            assert registry.resolve_owner("second_box").fingerprint == fp_second

            # Reverse query on the modified file must not swap records.
            assert statuses(modified.obligations_for("second_box")) == [
                (1, "closed"),
                (2, "closed"),
            ]
            assert statuses(modified.obligations_for("first_box")) == [
                (1, "closed"),
                (2, "pending"),
            ]
        finally:
            modified.close()

    def test_busy_file_with_many_unrelated_lemmas(self, tmp_path):
        lines = ["(* many unrelated proofs *)"]
        for i in range(60):
            lines.append(
                f"Lemma unrelated_busy_{i:02d} (n : nat) : n = n. Proof. reflexivity. Qed."
            )
        lines.extend(SAMPLE.read_text(encoding="utf-8").splitlines())
        busy = tmp_path / "busy.v"
        busy.write_text("\n".join(lines) + "\n", encoding="utf-8")

        pf = open_pf(busy)
        try:
            pf.run()
            lemma_proofs = [p for p in pf.proofs if p.type.name == "LEMMA"]
            assert len(lemma_proofs) >= 61
            assert len(pf.open_proofs) == 1
            assert normalize(pf.open_proofs[0].text).startswith(
                "Obligation 2 of first_box"
            )
            registry = pf.obligation_registry()
            assert statuses(registry.for_owner("first_box")) == [
                (1, "closed"),
                (2, "pending"),
            ]
            assert statuses(registry.for_owner("second_box")) == [
                (1, "closed"),
                (2, "closed"),
            ]
            taken = pf.steps_taken
            for _ in range(5):
                pf.obligations_for("first_box")
            assert pf.steps_taken == taken == len(pf.steps)
        finally:
            pf.close()


@pytest.mark.skipif(not HAS_COQC, reason="coqc is required")
class TestRealCoqCompilation:
    def test_completed_sample_and_downstream_import(self, tmp_path):
        done = tmp_path / "obligation_sample_done.v"
        user = tmp_path / "obligation_user.v"
        shutil.copyfile(DONE, done)
        shutil.copyfile(FIX / "obligation_user.v", user)

        env = os.environ.copy()
        compile_done = subprocess.run(
            ["coqc", "-q", "-Q", ".", "ObligationOwner", done.name],
            cwd=tmp_path, capture_output=True, text=True, timeout=180, env=env,
        )
        assert compile_done.returncode == 0, compile_done.stderr
        compile_user = subprocess.run(
            ["coqc", "-q", "-Q", ".", "ObligationOwner", user.name],
            cwd=tmp_path, capture_output=True, text=True, timeout=180, env=env,
        )
        assert compile_user.returncode == 0, compile_user.stderr
        assert (tmp_path / "obligation_user.vo").exists()

    def test_before_sample_is_rejected_naming_target(self, tmp_path):
        before = tmp_path / "sample.v"
        shutil.copyfile(SAMPLE, before)
        result = subprocess.run(
            ["coqc", "-q", before.name],
            cwd=tmp_path, capture_output=True, text=True, timeout=180,
        )
        combined = result.stdout + result.stderr
        assert result.returncode != 0
        assert "first_box_obligation_2" in combined
