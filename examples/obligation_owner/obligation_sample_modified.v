(* Post-edit state: the first_box definition body was modified (the S branch
   now returns "S m + 0" instead of "S m"). Coq regenerates first_box
   obligation 2 with a new type and owner fingerprint; the previous
   "reflexivity" proof no longer matches the regenerated goal, so the new
   obligation is pending again and is the last open command. second_box is
   unchanged and its records must not be swapped with first_box's when
   queries are issued in reverse order. *)

Program Definition first_box (n : nat) : { x : nat | x = n } :=
  match n with
  | 0 => 0
  | S m => S m + 0
  end.

Lemma first_box_bridge (n : nat) : n = n.
Proof.
  reflexivity.
Qed.

Program Definition second_box (n : nat) : { x : nat | x = n } :=
  match n with
  | 0 => 0
  | S m => S m
  end.

Obligation 1 of second_box.
  intros; reflexivity.
Qed.

Obligation 2 of second_box.
  intros; reflexivity.
Qed.

Obligation 1 of first_box.
  intros; reflexivity.
Qed.

(* Regenerated first_box obligation 2, left pending as the final command. *)
Obligation 2 of first_box.
