(* Version 3 of the same short document: the broken exercise is repaired
   by using the strict boundary premise.  The tail target is checked
   again from the current content; no success from version 1 is reused. *)

Require Import Coq.Arith.Arith.

Lemma warm_step : 1 + 1 = 2.
Proof.
  reflexivity.
Qed.

Compute (2 + 2).

Lemma broken_step (count bound : nat) (h_lt : count < bound) :
  count + 1 <= bound.
Proof.
  rewrite Nat.add_1_r.
  exact h_lt.
Qed.

Lemma tail_target (n : nat) : n = n.
Proof.
  reflexivity.
Qed.
