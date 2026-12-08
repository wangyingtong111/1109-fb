(* Version 1 of the same short document: everything passes, including
   the tail target `tail_target`. *)

Require Import Coq.Arith.Arith.

Lemma warm_step : 1 + 1 = 2.
Proof.
  reflexivity.
Qed.

Compute (2 + 2).

Lemma tail_target (n : nat) : n = n.
Proof.
  reflexivity.
Qed.
