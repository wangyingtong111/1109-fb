(* -*- coq -*-

   Reference solutions for the four exercises in MirrorRead.v.

   The exercise file keeps the lemmas as [Admitted] so learners can fill them
   in; this file re-states and proves each one independently to show that the
   hints are sufficient.  Compile with:

      coqc MirrorRead.v
      coqc ExercisesSolved.v
*)

Require Import MirrorRead.
Require Import List.
Import ListNotations.

(* 1. Empty route: a leaf is read, a node is not. *)
Lemma solved_empty_route :
  forall A (t : tree A),
    lookup t nil = match t with
                   | Leaf v => Some v
                   | Node _ _ => None
                   end.
Proof.
  intros A t. destruct t; cbn; reflexivity.
Qed.

(* 2. Stopping exactly at a reachable leaf always succeeds, including at 0. *)
Lemma solved_stop_at_leaf :
  forall (t : tree nat) p v,
    Reachable p t v -> lookup t p = Some v.
Proof.
  intros t p v H. apply lookup_some_iff_reachable. exact H.
Qed.

(* 3. Extra directions past a leaf make the read fail. *)
Lemma solved_route_past_leaf :
  forall (v : nat) (p : route),
    p <> nil -> lookup (Leaf v) p = None.
Proof.
  intros v p Hne. destruct p as [| d q].
  - contradiction Hne. reflexivity.
  - cbn. reflexivity.
Qed.

(* 4. The one-leaf tree only accepts the empty route. *)
Lemma solved_single_leaf :
  forall (v : nat) p,
    lookup (Leaf v) p = match p with
                        | nil => Some v
                        | _ :: _ => None
                        end.
Proof.
  intros v p. destruct p; cbn; reflexivity.
Qed.
