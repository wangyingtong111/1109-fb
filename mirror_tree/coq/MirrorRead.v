(* -*- coq -*-

   Mirror-tree reads, formalized.

   A binary tree keeps sample values at its leaves.  A route is a list of
   left/right directions that we follow from the root.  Mirroring a tree
   swaps every node; reading the mirrored tree along a route [p] is exactly
   reading the original tree along the reversed-direction route.

   The main theorem [mirror_read] is proved for *every* finite tree and
   *every* route, including routes that fall off the tree: a missing sample
   is reported as [None], never silently turned into 0.  The exercises at the
   end isolate empty routes, stopping exactly at a leaf, and routes that ask
   to keep going past a leaf.

   Compile with:

      coqc MirrorRead.v
*)

Require Import List.
Import ListNotations.

Set Implicit Arguments.

(* A direction tells us which branch to take at a node. *)
Inductive direction : Type :=
| Left  : direction
| Right : direction.

(* A route is a sequence of directions, read head-first from the root. *)
Definition route : Type := list direction.

(* Finite binary trees with the sample points at the leaves. *)
Inductive tree (A : Type) : Type :=
| Leaf : A -> tree A
| Node : tree A -> tree A -> tree A.

Arguments Leaf {A} _.
Arguments Node {A} _ _.

(* Mirroring a direction swaps left and right. *)
Definition flip (d : direction) : direction :=
  match d with
  | Left  => Right
  | Right => Left
  end.

(* Reversing a route flips every direction.  This is the route taken through
   the mirrored tree to reach the same physical sample. *)
Fixpoint reverse_route (p : route) : route :=
  match p with
  | nil       => nil
  | d :: rest => flip d :: reverse_route rest
  end.

(* The mirror image of a tree swaps the two subtrees of every node. *)
Fixpoint mirror {A : Type} (t : tree A) : tree A :=
  match t with
  | Leaf v      => Leaf v
  | Node l r    => Node (mirror r) (mirror l)
  end.

(* A read follows the route and returns the sample it reaches, or [None] if
   the route ends at a node or asks to continue past a leaf.  Returning an
   [option] means a genuine sample equal to 0 is [Some 0], which can never be
   confused with "no sample". *)
Fixpoint lookup {A : Type} (t : tree A) (p : route) : option A :=
  match t, p with
  | Leaf v,      nil       => Some v
  | Leaf _,      _ :: _    => None
  | Node _ _,    nil       => None
  | Node l _,    Left  :: q => lookup l q
  | Node _ r,    Right :: q => lookup r q
  end.

(* ------------------------------------------------------------------ *)
(* Structural lemmas.                                                 *)
(* ------------------------------------------------------------------ *)

Lemma flip_involutive : forall d, flip (flip d) = d.
Proof.
  intros []; reflexivity.
Qed.

Lemma reverse_route_involutive : forall p, reverse_route (reverse_route p) = p.
Proof.
  induction p as [| d q IH]; cbn.
  - reflexivity.
  - rewrite IH, flip_involutive. reflexivity.
Qed.

(* Mirroring twice gives the original tree back, for any finite tree. *)
Theorem mirror_involutive : forall A (t : tree A), mirror (mirror t) = t.
Proof.
  intros A t. induction t as [v | l IHl r IHr]; cbn.
  - reflexivity.
  - rewrite IHr, IHl. reflexivity.
Qed.

(* ------------------------------------------------------------------ *)
(* Main theorem: exact correspondence between the two observations.   *)
(* ------------------------------------------------------------------ *)

(* Reading [mirror t] along [p] is the same observation as reading [t]
   along [reverse_route p].  The statement is deliberately unconditional on
   the route being valid: [None] on one side must be [None] on the other. *)
Theorem mirror_read :
  forall A (t : tree A) (p : route),
    lookup (mirror t) p = lookup t (reverse_route p).
Proof.
  intros A t. induction t as [v | l IHl r IHr]; intros p.
  - (* Leaf: no branch can be taken, so every non-empty route fails on both
       sides; the empty route reaches the same leaf value. *)
    destruct p as [| d q]; cbn; reflexivity.
  - (* Node: the swapped subtree and the flipped direction line up. *)
    destruct p as [| d q]; cbn.
    + reflexivity.
    + destruct d; cbn; [ apply IHr | apply IHl ].
Qed.

(* The correspondence goes both ways: apply [mirror_read] to the mirrored
   tree and use the two involution lemmas. *)
Corollary mirror_read_back :
  forall A (t : tree A) (p : route),
    lookup t p = lookup (mirror t) (reverse_route p).
Proof.
  intros A t p.
  assert (H := mirror_read t (reverse_route p)).
  rewrite reverse_route_involutive in H.
  symmetry. exact H.
Qed.

(* ------------------------------------------------------------------ *)
(* What counts as a legal read?                                        *)
(* ------------------------------------------------------------------ *)

(* A sample is reachable along [p] exactly when the route consumes a whole
   root-to-leaf path.  This is the inductive account of a legal target. *)
Inductive Reachable {A : Type} : route -> tree A -> A -> Prop :=
| reach_leaf  : forall v, Reachable nil (Leaf v) v
| reach_left  : forall p l r v,
    Reachable p l v -> Reachable (Left :: p) (Node l r) v
| reach_right : forall p l r v,
    Reachable p r v -> Reachable (Right :: p) (Node l r) v.

(* [lookup] agrees with the inductive specification.  In particular a read
   of [Some 0] is backed by a leaf that actually holds 0. *)
Theorem lookup_some_iff_reachable :
  forall A (t : tree A) p v, lookup t p = Some v <-> Reachable p t v.
Proof.
  intros A t. induction t as [a | l IHl r IHr]; intros p v; cbn.
  - destruct p as [| d q].
    + split; intros H; inversion H; subst; constructor.
    + split; intros H; inversion H.
  - destruct p as [| d q]; split.
    + intros H. inversion H.
    + intros H. inversion H.
    + intros H. destruct d; constructor;
        [ apply IHl | apply IHr ]; exact H.
    + intros H. inversion H as [| p0 l0 r0 v0 Hsub | p0 l0 r0 v0 Hsub];
        subst; [ apply IHl | apply IHr ]; exact Hsub.
Qed.

(* ------------------------------------------------------------------ *)
(* Locating the first divergence of an invalid route.                  *)
(* ------------------------------------------------------------------ *)

(* The result of walking a route, with the position recorded when it breaks.
   [depth] counts the edges already followed before the problem. *)
Inductive Diagnosis (A : Type) : Type :=
| Found            : A -> Diagnosis A
| HitLeafStillGoing : A -> nat -> Diagnosis A
| FellOffNode      : nat -> Diagnosis A.

Arguments Found {A} _.
Arguments HitLeafStillGoing {A} _ _.
Arguments FellOffNode {A} _.

Fixpoint diagnose {A : Type} (t : tree A) (p : route) : Diagnosis A :=
  match t, p with
  | Leaf v, nil      => Found v
  | Leaf v, _ :: _   => HitLeafStillGoing v 0
  | Node _ _, nil    => FellOffNode 0
  | Node l r, d :: q =>
      let continue := diagnose (if d then l else r) q in
      match continue with
      | Found v              => Found v
      | HitLeafStillGoing v k => HitLeafStillGoing v (S k)
      | FellOffNode k        => FellOffNode (S k)
      end
  end.

(* A diagnosis predicts exactly what [lookup] reports.  Every non-[Found]
   outcome is a genuine [None], never a fabricated zero. *)
Theorem diagnose_lookup :
  forall A (t : tree A) p,
    match diagnose t p with
    | Found v              => lookup t p = Some v
    | HitLeafStillGoing _ _ => lookup t p = None
    | FellOffNode _        => lookup t p = None
    end.
Proof.
  intros A t. induction t as [a | l IHl r IHr]; intros p.
  - destruct p as [| d q]; cbn; reflexivity.
  - destruct p as [| d q].
    + cbn. reflexivity.
    + cbn. destruct d.
      * specialize (IHl q). destruct (diagnose l q); exact IHl.
      * specialize (IHr q). destruct (diagnose r q); exact IHr.
Qed.

(* ================================================================== *)
(* Exercises: fill in the proofs (hints in comments).                  *)
(* ================================================================== *)

(* 1. The empty route only reads a leaf; at a node it finds nothing.
      Hint: split on the tree and use [cbn]. *)
Lemma exercise_empty_route :
  forall A (t : tree A),
    lookup t nil = match t with
                   | Leaf v => Some v
                   | Node _ _ => None
                   end.
Admitted.

(* 2. Stopping exactly when you reach a leaf always succeeds, even when the
      stored sample is 0.  Hint: induction on the tree; the node cases are
      the two [Reachable] constructors. *)
Lemma exercise_stop_at_leaf :
  forall (t : tree nat) p v,
    Reachable p t v -> lookup t p = Some v.
Admitted.

(* 3. A route that still has directions left when it reaches a leaf can
      never produce a sample: once the walk is at a leaf, any extra
      directions make the read fail.  Hint: induction on the remaining
      route; the base case is [reflexivity] and the step case follows from
      the induction hypothesis after [cbn]. *)
Lemma exercise_route_past_leaf :
  forall (v : nat) (p : route),
    p <> nil -> lookup (Leaf v) p = None.
Admitted.

(* 4. The one-leaf tree reads the same value from every valid observation:
      the empty route only.  Hint: [destruct p]; both goals are [reflexivity]. *)
Lemma exercise_single_leaf :
  forall (v : nat) p,
    lookup (Leaf v) p = match p with
                        | nil => Some v
                        | _ :: _ => None
                        end.
Admitted.

(* ================================================================== *)
(* Worked example with a real 0 leaf: the naive comparison trap.       *)
(* ================================================================= *)

(* Tree with 0 on the left and 7 on the right. *)
Definition zero_tree : tree nat := Node (Leaf 0) (Leaf 7).

(* A legal read of 0 is [Some 0]: an existing sample, distinct from [None]. *)
Example zero_is_a_real_sample : lookup zero_tree (Left :: nil) = Some 0.
Proof. reflexivity. Qed.

(* Continuing past that leaf is [None], not 0. *)
Example past_the_zero_leaf_is_missing :
  lookup zero_tree (Left :: Left :: nil) = None.
Proof. reflexivity. Qed.

(* In the mirror, the same samples sit at the flipped routes. *)
Example mirror_swaps_the_samples :
  lookup (mirror zero_tree) (Right :: nil) = Some 0 /\
  lookup (mirror zero_tree) (Left :: nil)  = Some 7.
Proof. cbn. split; reflexivity. Qed.

(* The general theorem checks the correspondence without re-proving anything
   about this particular tree. *)
Example generic_theorem_handles_zero_tree :
  forall p, lookup (mirror zero_tree) p =
            lookup zero_tree (reverse_route p).
Proof. intros p. apply mirror_read. Qed.
