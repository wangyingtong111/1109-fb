(* Version 2 of the same short document: a broken exercise is inserted
   before `tail_target`.  Batch checking stops at the broken lemma, so
   the tail target is never sent to the kernel in this version. *)

Require Import Coq.Arith.Arith.

Lemma warm_step : 1 + 1 = 2.
Proof.
  reflexivity.
Qed.

Compute (2 + 2).

Lemma broken_step (count bound : nat) (h_le : count <= bound) :
  count + 1 <= bound.
Proof.
  rewrite Nat.add_1_r.
  exact h_le.
Qed.

Lemma tail_target (n : nat) : n = n.
Proof.
  reflexivity.
Qed.
