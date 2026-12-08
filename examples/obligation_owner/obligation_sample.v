(* CoqPyt obligation-owner scenario.

   Two very small Program Definitions each generate two proof obligations.
   A local auxiliary Lemma is sandwiched between the two definitions.

   State of this sample ("before filling the short obligation"):
   - second_box obligations 1 and 2 are closed; their displayed goal texts
     are identical to first_box's corresponding goals, so identity must
     never be based on goal text alone.
   - first_box obligation 1 is closed by a one-line automatic proof (the
     auto-closable item).
   - first_box obligation 2 is the short obligation the user wants to fill;
     it is intentionally left open as the last command of the file, so the
     carrying declaration first_box stays unavailable to other files.

   The completed version is obligation_sample_done.v; the modified version
   (first_box definition changed, obligation regenerated) is
   obligation_sample_modified.v.
*)

Program Definition first_box (n : nat) : { x : nat | x = n } :=
  match n with
  | 0 => 0
  | S m => S m
  end.

(* Local auxiliary lemma sandwiched between the two Program definitions.
   It is an ordinary Lemma: it must keep appearing in the regular proof
   list, independently of the obligation registry. *)
Lemma first_box_bridge (n : nat) : n = n.
Proof.
  reflexivity.
Qed.

Program Definition second_box (n : nat) : { x : nat | x = n } :=
  match n with
  | 0 => 0
  | S m => S m
  end.

(* second_box obligations: same displayed goal types as first_box's. *)
Obligation 1 of second_box.
  intros; reflexivity.
Qed.

Obligation 2 of second_box.
  intros; reflexivity.
Qed.

(* first_box obligation 1: trivial reflexivity after introducing the
   branch equation. This is the auto-closable item. *)
Obligation 1 of first_box.
  intros; reflexivity.
Qed.

(* THE short obligation the user is asked to fill (first_box obligation 2).
   The branch-refined goal is "S m = S m"; the expected short proof is:

       intros; reflexivity.
   Qed.

   It is left open on purpose as the final command. *)
Obligation 2 of first_box.
