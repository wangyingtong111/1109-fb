(* Same bare declaration name `bounded_step` in two distinct modules.
   Both are reached and accepted; the annotator must report coverage
   under the qualified names ModuleA.bounded_step and
   ModuleB.bounded_step separately. *)

Require Import Coq.Arith.Arith.

Module ModuleA.

  Lemma bounded_step (count bound : nat) (h_lt : count < bound) :
    count + 1 <= bound.
  Proof.
    rewrite Nat.add_1_r.
    exact h_lt.
  Qed.

End ModuleA.

Module ModuleB.

  Lemma bounded_step (count bound : nat) (h_lt : count < bound) :
    count + 1 <= bound.
  Proof.
    rewrite Nat.add_1_r.
    exact h_lt.
  Qed.

End ModuleB.

Check ModuleA.bounded_step.
Check ModuleB.bounded_step.
