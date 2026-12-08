(* Alectryon evidence lesson: a finite search witness and computed values. *)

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

(* alectryon-evidence: id=witness_value proof=witness_has_even witness=witness label="selected witness" *)
Compute match witness with Some n => n | None => 0 end.

(* alectryon-evidence: id=witness_square proof=witness_has_even witness=witness label="square of witness" *)
Compute match witness with Some n => n * n | None => 0 end.

(* alectryon-evidence: id=even_candidates proof=witness_has_even witness=witness depends=candidates label="even candidates" *)
Compute List.filter Nat.even candidates.

(* alectryon-evidence: id=even_count proof=witness_has_even witness=witness depends=candidates label="number of even candidates" *)
Compute List.length (List.filter Nat.even candidates).

Lemma debug_same_text : True.
Proof.
  idtac "DEBUG witness=4 square=16 evens=[4; 6; 12] count=3".
  exact I.
Qed.

(* alectryon-evidence: id=long_witness_series proof=witness_has_even witness=witness label="long bounded print" *)
Compute List.map
  (fun i => i + match witness with Some n => n | None => 0 end)
  (List.seq 0 120).
