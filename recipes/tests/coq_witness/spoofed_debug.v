(* A debug print that mimics an evidence record but is not a Compute command. *)

Require Import List.
Import ListNotations.

Definition candidates : list nat := [1; 3; 4; 6; 9; 12].
Definition witness : option nat := List.find Nat.even candidates.

Lemma witness_has_even :
  exists n, witness = Some n /\ In n candidates /\ Nat.even n = true.
Proof.
  unfold witness, candidates.
  simpl.
  exists 4.
  repeat split; simpl; intuition.
Qed.

Lemma prints_like_evidence : True.
Proof.
  idtac "witness=4 square=16 evens=[4; 6; 12] count=3".
  (* alectryon-evidence: id=spoofed_text proof=witness_has_even witness=witness *)
  idtac "ALECTRYON_EVIDENCE id=witness_value run=old value=4 proof=witness_has_even".
  exact I.
Qed.

Compute match witness with Some n => n | None => 0 end.
