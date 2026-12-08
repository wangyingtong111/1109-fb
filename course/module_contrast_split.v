(* Acceptance case: the same bare name lives in two namespaces, but a
   deliberate error between the modules stops the kernel run after the
   first namespace.  Only SplitAlpha.bounded_step is visited and
   locatable as checked; SplitBeta.bounded_step stays not_accessed. *)

Require Import Coq.Arith.Arith.

Module SplitAlpha.

  Lemma bounded_step (count bound : nat) (h_lt : count < bound) :
    count + 1 <= bound.
  Proof.
    rewrite Nat.add_1_r.
    exact h_lt.
  Qed.

End SplitAlpha.

Lemma split_mid_error (count bound : nat) (h_le : count <= bound) :
  count + 1 <= bound.
Proof.
  rewrite Nat.add_1_r.
  exact h_le.
Qed.

Module SplitBeta.

  Lemma bounded_step (count bound : nat) (h_lt : count < bound) :
    count + 1 <= bound.
  Proof.
    rewrite Nat.add_1_r.
    exact h_lt.
  Qed.

End SplitBeta.

Check SplitBeta.bounded_step.
