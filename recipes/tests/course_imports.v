(* A complete, independently compilable version of the course above. *)

From Coq Require Import List PeanoNat.
Import ListNotations.

(* Section 1: a tiny auxiliary lemma. *)
Lemma aux_nat_refl : forall n : nat, n = n.
Proof. reflexivity. Qed.

Check aux_nat_refl.

(* Section 2: deduplication preserves membership. *)
Fixpoint dedup (xs : list nat) : list nat :=
  match xs with
  | [] => []
  | x :: xs =>
      if in_dec Nat.eq_dec x xs then dedup xs else x :: dedup xs
  end.

Lemma dedup_In : forall (xs : list nat) (x : nat),
  In x (dedup xs) -> In x xs.
Proof.
  induction xs as [| y ys IH]; intros x Hin.
  - inversion Hin.
  - simpl in Hin.
    destruct (in_dec Nat.eq_dec y ys) as [Hin_y | Hnot_y].
    + right. apply IH. exact Hin.
    + destruct Hin as [Heq | Hin].
      * left. exact Heq.
      * right. apply IH. exact Hin.
Qed.

Check dedup_In.
