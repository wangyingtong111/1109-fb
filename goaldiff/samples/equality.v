From Coq Require Import List.
Import ListNotations.

(* A long hypothesis and a long conclusion so that the narrow and wide
   pretty-printing margins lay the text out differently while the underlying
   proof obligation is identical. *)
Lemma layout_same (A : Type) (f g : A -> A) (xs ys : list A)
      (Hlong : map f (map g xs ++ ys) =
               map (fun z => f (g z)) xs ++ map f ys) :
    map f (map g xs ++ ys) ++ [] = map f (map g xs ++ ys).
Proof.
  rewrite app_nil_r.
  reflexivity.
Qed.

(* A hypothesis whose type genuinely changes between two variants of the
   exercise (the equation is reversed).  The obligation is different even
   though the hypothesis keeps the same name. *)
Lemma changed_hypothesis (n m : nat) (H : n = m) : n + n = m + m.
Proof.
  rewrite H.
  reflexivity.
Qed.

(* The same lemma written with different display names only.  After alpha-
   normalization this is the very same obligation as ``changed_hypothesis``'s
   starting goal, so it must not be reported as a new obligation. *)
Lemma renamed_hypothesis (a b : nat) (Hab : a = b) : a + a = b + b.
Proof.
  rewrite Hab.
  reflexivity.
Qed.
