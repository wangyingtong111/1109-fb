(* Downstream file: after obligation_sample_done.v is compiled, another file
   can import the library and reference the definition that carried the
   completed obligations. *)

Require Import ObligationOwner.obligation_sample_done.

Definition call_first_box (n : nat) : nat :=
  proj1_sig (first_box n).

Lemma call_first_box_eq (n : nat) : call_first_box n = n.
Proof.
  unfold call_first_box.
  apply first_box_usable.
Qed.
