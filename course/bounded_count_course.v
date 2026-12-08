(* =====================================================================
   Course section: bounded counting and checked spans.

   Order of the section matters for batch checking:
     1. a small proof that passes;
     2. pure computation examples (each reports its own result);
     3. the original non-strict boundary premise and the proof beside
        the missing lemma;
     4. the new bounded-count lemma with the STRICT premise;
     5. the equality control: being exactly at the bound is not a legal
        step that stays inside the bound;
     6. the same declaration name in two distinct modules;
     7. the deliberate broken exercise (stops the kernel run here);
     8. short successor proofs that are therefore not accessed in this
        run until the exercise is repaired.
   ===================================================================== *)

Require Import Coq.Arith.Arith.

(* --- 1. A small proof that is accepted by the kernel. ---------------- *)

Lemma warmup_reflexivity : forall n : nat, n = n.
Proof.
  intros n.
  reflexivity.
Qed.

(* --- 2. Pure computation: the example notes its own execution result. *)

Compute (2 + 3 * 4).

Eval compute in (Nat.succ (2 + 3)).

(* --- 3. The original boundary premise and the adjacent existing proof.
   The count is bounded with the NON-STRICT hypothesis h_le : count <=
   upper.  This premise is intentionally preserved unchanged.            *)

Lemma count_within_upper (count upper : nat) (h_le : count <= upper) :
  count <= upper.
Proof.
  exact h_le.
Qed.

(* --- 4. The missing bounded-count short lemma.
   If the count is STRICTLY below the upper bound, one more step keeps
   it within the bound.  Nat.add_1_r turns count + 1 into S count, and
   `count < bound` is definitionally `S count <= bound`.               *)

Lemma step_stays_within_bound (count bound : nat)
    (h_lt : count < bound) : count + 1 <= bound.
Proof.
  rewrite Nat.add_1_r.
  exact h_lt.
Qed.

Check step_stays_within_bound 2 5.

(* --- 5. Equality control.
   When count equals the bound, advancing once leaves the bound: the
   equality case is a contrast, NOT a legal in-bounds advance.          *)

Lemma equality_at_bound_exceeds (bound : nat) : bound + 1 > bound.
Proof.
  rewrite Nat.add_1_r.
  apply Nat.lt_succ_diag_r.
Qed.

Compute (Nat.leb (3 + 1) 3).

(* --- 6. Same declaration name in two different modules.
   Coverage is tracked by qualified name, so each module keeps its own
   checked result.                                                     *)

Module CourseAlpha.
  Lemma bounded_step (count bound : nat) (h_lt : count < bound) :
    count + 1 <= bound.
  Proof.
    rewrite Nat.add_1_r.
    exact h_lt.
  Qed.
End CourseAlpha.

Module CourseBeta.
  Lemma bounded_step (count bound : nat) (h_lt : count < bound) :
    count + 1 <= bound.
  Proof.
    rewrite Nat.add_1_r.
    exact h_lt.
  Qed.
End CourseBeta.

Check CourseAlpha.bounded_step.
Check CourseBeta.bounded_step.

(* --- 7. Deliberate exercise with an error.
   The student keeps the OLD non-strict premise (count <= bound) and
   tries to derive the strict step.  Coq rejects `exact h_le`:
   h_le : count <= bound cannot prove S count <= bound.  Batch
   checking stops at this command; the tail below is not accessed.     *)

Lemma exercise_broken_advance (count bound : nat)
    (h_le : count <= bound) : count + 1 <= bound.
Proof.
  rewrite Nat.add_1_r.
  exact h_le.
Qed.

(* --- 8. Short successor proofs after the error.
   They are valid on their own (and pass in the recovered document),
   but a run that stops at exercise_broken_advance never reaches them. *)

Lemma successor_double_zero : 0 + 0 = 0.
Proof.
  reflexivity.
Qed.

Lemma successor_identity (n : nat) : n = n.
Proof.
  reflexivity.
Qed.

Example successor_add_assoc_small : (1 + 2) + 3 = 1 + (2 + 3).
Proof.
  reflexivity.
Qed.
