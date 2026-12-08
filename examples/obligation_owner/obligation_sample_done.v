(* Completed version of obligation_sample.v: first_box obligation 2 has been
   filled with the short proof. The whole file compiles with coqc and both
   carrying declarations are usable from another file. *)

Program Definition first_box (n : nat) : { x : nat | x = n } :=
  match n with
  | 0 => 0
  | S m => S m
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

Obligation 1 of first_box.
  intros; reflexivity.
Qed.

Obligation 2 of first_box.
  intros; reflexivity.
Qed.

Obligation 1 of second_box.
  intros; reflexivity.
Qed.

Obligation 2 of second_box.
  intros; reflexivity.
Qed.

Check first_box.
Check second_box.

Lemma first_box_usable (n : nat) : proj1_sig (first_box n) = n.
Proof.
  destruct n as [|m]; simpl; reflexivity.
Qed.
