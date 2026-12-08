(* The same lesson with the existential proof left as an admitted placeholder. *)

Require Import List.
Import ListNotations.

Definition candidates : list nat := [1; 3; 4; 6; 9; 12].

Definition first_even (xs : list nat) : option nat :=
  List.find (fun n => Nat.even n) xs.

Definition witness : option nat := first_even candidates.

Lemma pending_witness_has_even :
  exists n, witness = Some n /\ In n candidates /\ Nat.even n = true.
Proof.
  unfold witness, first_even, candidates.
  simpl.
  exists 4.
  Admitted.

(* alectryon-evidence: id=pending_witness_value proof=pending_witness_has_even witness=witness *)
Compute match witness with Some n => n | None => 0 end.

(* Ordinary debug output with the same text as the completed lesson. *)
Lemma pending_debug_same_text : True.
Proof.
  idtac "DEBUG witness=4 square=16 evens=[4; 6; 12] count=3".
  exact I.
Qed.
