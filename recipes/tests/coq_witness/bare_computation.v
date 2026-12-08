(* A directive-free lesson: the recorder must discover real Compute commands
   and link them to the completed existential proof on its own. *)

Require Import List.
Import ListNotations.

Definition candidates : list nat := [1; 3; 4; 6; 9; 12].

Definition first_even (xs : list nat) : option nat :=
  List.find (fun n => Nat.even n) xs.

Definition witness : option nat := first_even candidates.

Lemma witness_has_even :
  exists n, witness = Some n /\ In n candidates /\ Nat.even n = true.
Proof.
  unfold witness, first_even, candidates.
  simpl.
  exists 4.
  repeat split; simpl; intuition.
Qed.

Compute match witness with Some n => n | None => 0 end.

Compute match witness with Some n => n * n | None => 0 end.

Compute List.filter Nat.even candidates.

Compute List.length (List.filter Nat.even candidates).

Lemma debug_same_text : True.
Proof.
  idtac "DEBUG witness=4 square=16 evens=[4; 6; 12] count=3".
  exact I.
Qed.

Compute List.map
  (fun i => i + match witness with Some n => n | None => 0 end)
  (List.seq 0 120).
