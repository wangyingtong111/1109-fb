#!/usr/bin/env python3
"""End-to-end acceptance checks for declaration-scoped Coq obligation queries.

This script implements the scenario described in task
``coq-program-obligation-owner`` and is meant to be run with the real Coq
toolchain and coq-lsp available (the same environment used by CoqPyt's
integration tests)::

    python verify_obligation_owner.py

It cross-checks CoqPyt's obligation registry against:

* real ``coqc`` compilation before/after filling the short obligation;
* Coq's own pending-proof error naming the exact obligation;
* a second file that imports the compiled library and references the
  definition carrying the completed obligations;
* CoqPyt's regular ``Lemma`` proof list.

Every scenario clause from the prompt is asserted:

* two Program definitions with a local auxiliary Lemma between them;
* one auto-closable obligation, one explicitly filled short obligation and
  one obligation regenerated after editing the definition;
* before/after status matches real Coq results;
* identical displayed goal text for two consecutive obligations never causes
  misattribution (stable owner+index identity);
* undoing the fill restores the same obligation's pending state;
* scoped queries on one declaration do not re-execute the file and remain
  correct with many unrelated proofs;
* reverse query order (second owner first, then first) never swaps closed
  and pending records.

The process exits non-zero if any check fails.  A JSON summary is printed
as the last line (prefixed with ``VERIFY_RESULT ``).
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
FIX = ROOT / "examples" / "obligation_owner"

COQC = os.environ.get("COQPYT_COQC", "coqc")
COQTOP = os.environ.get("COQPYT_COQTOP", "coqtop")
COQ_LSP = os.environ.get("COQPYT_COQ_LSP", "coq-lsp")
TIMEOUT = int(os.environ.get("COQPYT_VERIFY_TIMEOUT", "240"))

checks = []


def check(name, condition, detail=""):
    checks.append({"name": name, "ok": bool(condition), "detail": str(detail)})
    mark = "PASS" if condition else "FAIL"
    print(f"[{mark}] {name}" + (f" -- {detail}" if detail and not condition else ""), flush=True)
    if not condition:
        print(f"        detail: {detail}", flush=True)


def section(title):
    print(f"\n===== {title} =====", flush=True)


def run_cmd(cmd, cwd=None, timeout=180, env=None):
    started = time.time()
    proc = subprocess.run(
        cmd,
        cwd=str(cwd) if cwd else None,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        env=env,
    )
    return {
        "rc": proc.returncode,
        "out": proc.stdout or "",
        "err": proc.stderr or "",
        "seconds": round(time.time() - started, 2),
    }


def coqc(path: Path, cwd: Path, extra=None):
    cmd = [COQC, "-q", *(extra or []), path.name]
    return run_cmd(cmd, cwd=cwd, timeout=180)


def copy_fixture(name: str, dst_dir: Path, new_name: str | None = None) -> Path:
    target = dst_dir / (new_name or name)
    shutil.copyfile(FIX / name, target)
    return target


def phase_coq_ground_truth(work: Path):
    section("Phase 0: real coqc / Coq query ground truth")

    before_dir = work / "before"
    after_dir = work / "after"
    user_dir = work / "user"
    modified_dir = work / "modified"
    for directory in (before_dir, after_dir, user_dir, modified_dir):
        directory.mkdir(parents=True, exist_ok=True)

    before_v = copy_fixture("obligation_sample.v", before_dir, "sample.v")
    result = coqc(before_v, before_dir)
    combined = result["out"] + result["err"]
    check(
        "coqc rejects the before sample with the pending first_box obligation",
        result["rc"] != 0
        and "There are pending proofs" in combined
        and "first_box_obligation_2" in combined,
        f"rc={result['rc']} {combined[-400:]}",
    )

    done_v = copy_fixture("obligation_sample_done.v", after_dir, "done.v")
    result = coqc(done_v, after_dir)
    check(
        "coqc compiles the completed sample and exposes first_box",
        result["rc"] == 0
        and re.search(r"first_box\s*:\s*forall n : nat", result["out"] + result["err"]) is not None,
        f"rc={result['rc']} { (result['out'] + result['err'])[-400:]}",
    )

    copy_fixture("obligation_sample_done.v", user_dir, "obligation_sample_done.v")
    copy_fixture("obligation_user.v", user_dir, "obligation_user.v")
    r1 = coqc(
        user_dir / "obligation_sample_done.v",
        user_dir,
        extra=["-Q", ".", "ObligationOwner"],
    )
    r2 = coqc(
        user_dir / "obligation_user.v",
        user_dir,
        extra=["-Q", ".", "ObligationOwner"],
    )
    check(
        "another file imports the compiled library and references the completed definition",
        r1["rc"] == 0 and r2["rc"] == 0 and (user_dir / "obligation_user.vo").exists(),
        f"done rc={r1['rc']} {r1['err'][-300:]}; user rc={r2['rc']} {r2['err'][-300:]}",
    )

    mod_v = copy_fixture("obligation_sample_modified.v", modified_dir, "modified.v")
    result = coqc(mod_v, modified_dir)
    combined = result["out"] + result["err"]
    check(
        "coqc reports the regenerated first_box obligation after the definition edit",
        result["rc"] != 0 and "first_box_obligation_2" in combined,
        f"rc={result['rc']} {combined[-400:]}",
    )


def open_proof_file(path: Path):
    from coqpyt.coq.proof_file import ProofFile

    return ProofFile(
        str(path),
        timeout=TIMEOUT,
        use_disk_cache=True,
        coq_lsp=COQ_LSP,
        coqtop=COQTOP,
    )


def status_tuple(records):
    return [(record.index, record.status.value) for record in records]


def phase_registry_readonly():
    section("Phase 1: CoqPyt declaration-scoped registry on the before sample")

    pf = open_proof_file(FIX / "obligation_sample.v")
    try:
        pf.run()
        check("ProofFile runs the whole sample", pf.checked, f"taken={pf.steps_taken}/{len(pf.steps)}")

        registry = pf.obligation_registry()
        print(registry.format_report(), flush=True)

        owner_names = registry.owner_names()
        check("owners are the two Program definitions in source order",
              owner_names == ["first_box", "second_box"], owner_names)

        first = registry.for_owner("first_box")
        second = registry.for_owner("second_box")
        check("first_box statuses are closed #1 and pending #2",
              status_tuple(first) == [(1, "closed"), (2, "pending")], status_tuple(first))
        check("second_box statuses are closed #1 and closed #2",
              status_tuple(second) == [(1, "closed"), (2, "closed")], status_tuple(second))
        check("public pending list contains only first_box#2",
              [r.stable_id for r in pf.pending_obligations] == [first[1].stable_id],
              [r.stable_id for r in pf.pending_obligations])
        check("public closed list has the three closed obligations",
              sorted((r.owner.name, r.index) for r in pf.closed_obligations)
              == [("first_box", 1), ("second_box", 1), ("second_box", 2)],
              [(r.owner.name, r.index) for r in pf.closed_obligations])
        check("no hard-to-locate obligations in the well-formed sample",
              pf.unlocated_obligations == [], [(r.label, r.goal) for r in pf.unlocated_obligations])

        goal_f1 = normalize(first[0].goal)
        goal_s1 = normalize(second[0].goal)
        goal_f2 = normalize(first[1].goal)
        goal_s2 = normalize(second[1].goal)
        check("identical displayed goals across owners are captured",
              bool(goal_f1) and goal_f1 == goal_s1 and goal_f2 == goal_s2,
              f"F1={goal_f1!r} S1={goal_s1!r} F2={goal_f2!r} S2={goal_s2!r}")
        ids = [r.stable_id for r in registry.records]
        check("stable identities are unique despite identical goal text",
              len(ids) == len(set(ids)) and first[0].stable_id != second[0].stable_id, ids)
        check("identity is owner+index based, not goal-text based",
              first[0].owner.full_name == "first_box" and first[0].index == 1
              and second[0].owner.full_name == "second_box" and second[0].index == 1
              and first[0].goal == second[0].goal)

        # Reverse query order: query the second declaration first.
        second_reverse = pf.obligations_for("second_box")
        first_after = pf.obligations_for("first_box")
        check("reverse query keeps second_box closed/closed",
              status_tuple(second_reverse) == [(1, "closed"), (2, "closed")],
              status_tuple(second_reverse))
        check("reverse query then first_box keeps closed/pending (no swap)",
              status_tuple(first_after) == [(1, "closed"), (2, "pending")],
              status_tuple(first_after))
        by_owner = pf.obligations_by_declaration()
        check("by_declaration keys are stable and order-independent",
              list(by_owner.keys()) == ["first_box", "second_box"]
              and status_tuple(by_owner["second_box"]) == [(1, "closed"), (2, "closed")]
              and status_tuple(by_owner["first_box"]) == [(1, "closed"), (2, "pending")],
              list(by_owner.keys()))

        bridge = [p for p in pf.proofs if "first_box_bridge" in p.text]
        check("ordinary Lemma proof list still contains the sandwiched helper",
              len(bridge) == 1 and bridge[0].program is None
              and any("reflexivity" in s.text for s in bridge[0].steps),
              [(p.text, p.program) for p in bridge])
        obligation_proofs = [p for p in pf.proofs if p.type.name == "OBLIGATION"]
        check("obligation commands remain in the proof list with owners",
              len(obligation_proofs) == 3
              and all(p.program is not None for p in obligation_proofs),
              [(p.text, p.program.text if p.program else None) for p in obligation_proofs])

        taken_before = pf.steps_taken
        started = time.time()
        for _ in range(200):
            scoped = registry.for_owner("first_box")
            assert len(scoped) == 2
        in_memory_seconds = time.time() - started
        check("repeated scoped registry queries are in-memory and fast",
              in_memory_seconds < 2.0, f"{in_memory_seconds:.3f}s for 200 queries")
        for _ in range(5):
            pf.obligations_for("first_box")
        check("scoped queries never re-execute the Coq file",
              pf.steps_taken == taken_before == len(pf.steps),
              f"taken={pf.steps_taken} total={len(pf.steps)}")

        fp_first_orig = registry.resolve_owner("first_box").fingerprint
        fp_second_orig = registry.resolve_owner("second_box").fingerprint
        return pf, fp_first_orig, fp_second_orig
    except Exception:
        pf.close()
        raise


def normalize(text):
    return " ".join((text or "").split())


def phase_fill_undo(work: Path):
    section("Phase 2: fill the short obligation, verify closed, undo restores pending")

    work_dir = work / "fill"
    work_dir.mkdir(parents=True, exist_ok=True)
    work_v = copy_fixture("obligation_sample.v", work_dir, "work.v")

    pf = open_proof_file(work_v)
    try:
        pf.run()
        registry = pf.obligation_registry()
        target = next(r for r in registry.for_owner("first_box") if r.index == 2)
        kid = target.stable_id
        check("target obligation starts pending with a stable id",
              target.status == ObligationStatusEnum.PENDING and kid, target)

        open_proof = next(
            p for p in pf.open_proofs
            if normalize(p.text).startswith("Obligation 2 of first_box")
        )
        pf.append_step(open_proof, "\n  intros; reflexivity.")
        pf.append_step(open_proof, "\nQed.")

        registry = pf.obligation_registry()
        filled = registry.get(kid)
        check("after filling, the same obligation id is closed",
              filled is not None and filled.status == ObligationStatusEnum.CLOSED
              and filled.stable_id == kid,
              None if filled is None else (filled.status, filled.stable_id, kid))
        check("the completed obligation moved into the closed proof list",
              any(
                  normalize(p.text).startswith("Obligation 2 of first_box")
                  and p.program is not None
                  and any("reflexivity" in s.text for s in p.steps)
                  for p in pf.proofs
              ),
              [p.text for p in pf.proofs])

        # Undo the completion: remove Qed then the tactic.
        pf.pop_step(open_proof)
        pf.pop_step(open_proof)
        registry = pf.obligation_registry()
        undone = registry.get(kid)
        check("after undo, the same obligation id returns to pending",
              undone is not None and undone.status == ObligationStatusEnum.PENDING
              and undone.stable_id == kid,
              None if undone is None else (undone.status, undone.stable_id))
        check("the obligation is open again in the proof model",
              any(normalize(p.text).startswith("Obligation 2 of first_box") for p in pf.open_proofs),
              [p.text for p in pf.open_proofs])

        # Re-apply the proof so the file on disk is the completed one, then
        # verify it with the real compiler and a downstream importer.
        pf.append_step(open_proof, "\n  intros; reflexivity.")
        pf.append_step(open_proof, "\nQed.")
        registry = pf.obligation_registry()
        refilled = registry.get(kid)
        check("re-filling closes the same obligation again",
              refilled is not None and refilled.status == ObligationStatusEnum.CLOSED,
              None if refilled is None else refilled.status)
    finally:
        pf.close()

    result = coqc(work_v, work_dir)
    combined = result["out"] + result["err"]
    check("CoqPyt-completed file compiles with real coqc",
          result["rc"] == 0 and "There are pending proofs" not in combined,
          f"rc={result['rc']} {combined[-500:]}")

    user_v = work_dir / "user_work.v"
    user_v.write_text(
        "Require Import work.\n\n"
        "Definition uses_first_box (n : nat) : nat := proj1_sig (first_box n).\n\n"
        "Check uses_first_box.\n",
        encoding="utf-8",
    )
    result = coqc(user_v, work_dir)
    check("a downstream file references the definition carried by the completed proof",
          result["rc"] == 0 and "uses_first_box" in result["out"],
          f"rc={result['rc']} {(result['out'] + result['err'])[-500:]}")


class ObligationStatusEnum:
    PENDING = "pending"
    CLOSED = "closed"


def phase_regeneration(fp_first_orig: str, fp_second_orig: str):
    section("Phase 3: regenerated obligation after editing the definition")

    pf = open_proof_file(FIX / "obligation_sample_modified.v")
    try:
        pf.run()
        registry = pf.obligation_registry()
        first = registry.for_owner("first_box")
        second = registry.for_owner("second_box")
        check("modified sample still has both owners in source order",
              registry.owner_names() == ["first_box", "second_box"], registry.owner_names())
        check("regenerated first_box#2 is pending with a new goal",
              status_tuple(first) == [(1, "closed"), (2, "pending")]
              and first[1].goal is not None and "+ 0" in normalize(first[1].goal),
              status_tuple(first) + [first[1].goal])
        fp_mod = registry.resolve_owner("first_box").fingerprint
        fp_second_mod = registry.resolve_owner("second_box").fingerprint
        check("edited first_box gets a new owner fingerprint (regeneration identity)",
              fp_mod != fp_first_orig, f"orig={fp_first_orig} mod={fp_mod}")
        check("unchanged second_box keeps the same owner fingerprint",
              fp_second_mod == fp_second_orig,
              f"orig={fp_second_orig} mod={fp_second_mod}")
        second_reverse = pf.obligations_for("second_box")
        first_after = pf.obligations_for("first_box")
        check("modified file reverse query does not swap records",
              status_tuple(second_reverse) == [(1, "closed"), (2, "closed")]
              and status_tuple(first_after) == [(1, "closed"), (2, "pending")],
              (status_tuple(second_reverse), status_tuple(first_after)))
        print(registry.format_report(), flush=True)
    finally:
        pf.close()


def phase_busy_file(work: Path):
    section("Phase 4: scoped checks in a file with many unrelated proofs")

    busy_dir = work / "busy"
    busy_dir.mkdir(parents=True, exist_ok=True)
    lines = [
        "(* Busy file: many unrelated ordinary lemmas before the obligation scenario. *)",
    ]
    for i in range(60):
        lines.append(
            f"Lemma unrelated_busy_{i:02d} (n : nat) : n = n. Proof. reflexivity. Qed."
        )
    lines.extend(
        (FIX / "obligation_sample.v").read_text(encoding="utf-8").splitlines()
    )
    busy_v = busy_dir / "busy.v"
    busy_v.write_text("\n".join(lines) + "\n", encoding="utf-8")

    pf = open_proof_file(busy_v)
    try:
        pf.run()
        closed_lemmas = [p for p in pf.proofs if p.type.name == "LEMMA"]
        check("all 60 unrelated Lemmas plus the bridge remain in the ordinary proof list",
              len(closed_lemmas) >= 61, f"lemma proofs={len(closed_lemmas)} total proofs={len(pf.proofs)}")
        check("busy file keeps exactly one open obligation",
              len(pf.open_proofs) == 1
              and normalize(pf.open_proofs[0].text).startswith("Obligation 2 of first_box"),
              [p.text for p in pf.open_proofs])
        registry = pf.obligation_registry()
        first = registry.for_owner("first_box")
        second = registry.for_owner("second_box")
        check("scoped query on the busy file returns correct owner records",
              status_tuple(first) == [(1, "closed"), (2, "pending")]
              and status_tuple(second) == [(1, "closed"), (2, "closed")],
              (status_tuple(first), status_tuple(second)))
        taken = pf.steps_taken
        started = time.time()
        for _ in range(10):
            pf.obligations_for("first_box")
        rebuild_seconds = time.time() - started
        check("repeated scoped queries on the busy file do not re-execute",
              pf.steps_taken == taken == len(pf.steps),
              f"taken={pf.steps_taken}/{len(pf.steps)} rebuilds={rebuild_seconds:.1f}s")
        print(f"busy-file registry built; 10 scoped rebuilds took {rebuild_seconds:.1f}s", flush=True)
    finally:
        pf.close()


def main():
    if not FIX.is_dir():
        print(f"Fixture directory missing: {FIX}", file=sys.stderr)
        return 2
    work = Path(tempfile.mkdtemp(prefix="coqpyt-obligation-"))
    print(f"work directory: {work}", flush=True)
    try:
        phase_coq_ground_truth(work)
        _pf, fp_first_orig, fp_second_orig = phase_registry_readonly()
        # Session A is closed by its caller? phase_registry_readonly returns
        # the open ProofFile; close it before opening more servers.
        _pf.close()
        phase_fill_undo(work)
        phase_regeneration(fp_first_orig, fp_second_orig)
        phase_busy_file(work)
    finally:
        shutil.rmtree(work, ignore_errors=True)

    passed = sum(1 for c in checks if c["ok"])
    total = len(checks)
    summary = {"passed": passed, "total": total, "failed": total - passed, "checks": checks}
    print("VERIFY_RESULT " + json.dumps(summary, ensure_ascii=False), flush=True)
    print(f"\n{passed}/{total} checks passed", flush=True)
    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(main())
