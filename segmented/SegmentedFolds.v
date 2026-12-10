(*|
================
Segmented folds
================

A signed correction stream is split into a finite number of *segments*.
Each segment owns its own input list and its own applicability condition;
the page records, for every segment, its concrete sum and a citable proof
state, instead of only the grand total.

The same grand total can arise from genuinely different situations
(a segment that cancels internally, two nonzero segments cancelling each
other, or an empty segment with no inputs at all): segment-local theorems
keep those situations distinguishable downstream.
|*)

From Coq Require Import ZArith List Lia.
Import ListNotations.
Open Scope Z_scope.

(** A single segment: a named, conditionally-applied chunk of corrections. *)
Record segment : Type :=
  { (** stable identifier used in generated lemma names *)
    seg_name : nat;
    (** the segment's own applicability condition, evaluated concretely *)
    seg_active : bool;
    (** the corrections that belong to this segment and no other *)
    seg_inputs : list Z }.

Definition seg_sum (s : segment) : Z :=
  fold_right Z.add 0 (seg_inputs s).

(** Whether this segment's local claim is satisfied: an inactive segment is
    vacuously admissible regardless of its inputs; an active segment must
    actually sum to zero. *)
Definition seg_holds (s : segment) : Prop :=
  if seg_active s then seg_sum s = 0 else True.

(** The contribution a segment makes to the grand total. *)
Definition seg_contrib (s : segment) : Z :=
  if seg_active s then seg_sum s else 0.

(** Total over an explicit sequence of segments. *)
Definition total (xs : list segment) : Z :=
  fold_right (fun s acc => seg_contrib s + acc) 0 xs.

(*|
General guarantees
==================

The first theorem is the workhorse: segment-wise computation equals the
single whole-stream fold, for any finite number of segments.
|*)

Lemma seg_sum_app (a b : list Z) :
  fold_right Z.add 0 (a ++ b) =
  fold_right Z.add 0 a + fold_right Z.add 0 b.
Proof.
  induction a as [| x a IH]; cbn.
  - reflexivity.
  - rewrite IH. ring.
Qed.

(** Every segment declares the inputs it covers; concatenating the active
    segments' own lists reproduces exactly the inputs of the whole stream. *)
Definition active_inputs (s : segment) : list Z :=
  if seg_active s then seg_inputs s else [].

(** Link one segment's numeric contribution to its owned input list. *)
Lemma contrib_eq_active_inputs (s : segment) :
  seg_contrib s = fold_right Z.add 0 (active_inputs s).
Proof.
  unfold seg_contrib, active_inputs.
  destruct (seg_active s); cbn.
  - reflexivity.
  - reflexivity.
Qed.

Lemma total_is_concat_sum (xs : list segment) :
  total xs =
  fold_right Z.add 0 (concat (map active_inputs xs)).
Proof.
  induction xs as [| s xs IH].
  - reflexivity.
  - unfold total. cbn [fold_right map concat].
    fold (total xs).
    rewrite contrib_eq_active_inputs, seg_sum_app, IH.
    reflexivity.
Qed.

(** Locality: the verdict on one segment depends only on its own fields.
    Changing another segment never flips this segment's ``seg_holds``. *)
Lemma seg_holds_local (s t : segment)
      (Hname : seg_name s = seg_name t)
      (Hact : seg_active s = seg_active t)
      (Hin : seg_inputs s = seg_inputs t) :
  seg_holds s <-> seg_holds t.
Proof.
  destruct s as [sn sa si], t as [tn ta ti].
  cbn in Hname, Hact, Hin. subst. reflexivity.
Qed.

(** An empty segment has a concrete, provable zero sum; it is distinct from
    a nonempty segment whose corrections merely cancel. *)
Lemma empty_seg_sum_zero (s : segment) (H : seg_inputs s = []) :
  seg_sum s = 0.
Proof.
  unfold seg_sum. rewrite H. reflexivity.
Qed.

(** Repeated corrections are handled like any other list: this pins down the
    concrete value instead of treating duplicates as a special "unknown". *)
Lemma sum_repeat (x : Z) (n : nat) :
  fold_right Z.add 0 (repeat x n) = Z.of_nat n * x.
Proof.
  induction n as [| n IH]; try reflexivity.
  cbn [repeat fold_right].
  rewrite IH.
    enough (Hsucc : Z.of_nat (S n) = Z.of_nat n + 1) by
      (rewrite Hsucc; nia).
    rewrite Nat2Z.inj_succ. nia.
Qed.

Lemma repeat_contrib (x : Z) (n : nat) (act : bool) :
  fold_right (fun s acc => seg_contrib s + acc) 0
             [{| seg_name := 0; seg_active := act;
                 seg_inputs := repeat x n |}]
  = if act then Z.of_nat n * x else 0.
Proof.
  destruct act; cbn.
  - unfold seg_contrib. cbn. rewrite sum_repeat. ring.
  - reflexivity.
Qed.

(** If every active segment cancels, the grand total is zero.  This is the
    only sense in which a total of zero implies anything segment-local. *)
Lemma all_hold_total_zero (xs : list segment)
      (H : forall s, In s xs -> seg_holds s) :
  total xs = 0.
Proof.
  induction xs as [| s xs IH].
  - reflexivity.
  - cbn [total fold_right].
    assert (Hs : seg_holds s) by (apply H; left; reflexivity).
    assert (Hrest : forall t, In t xs -> seg_holds t) by
      (intros t Ht; apply H; right; exact Ht).
    unfold seg_holds in Hs.
    destruct (seg_active s) eqn:E.
    + unfold seg_contrib. rewrite E, Hs. cbn. apply IH, Hrest.
    + unfold seg_contrib. rewrite E. cbn. apply IH, Hrest.
Qed.

(** Converse shape used by the generated page: a zero total alone does not
    make any particular active segment zero.  Two nonzero segments can
    cancel; the page must still display each segment's own signed value. *)
Remark two_nonzero_cancel :
  let a := {| seg_name := 1; seg_active := true;  seg_inputs := [3; -1] |} in
  let b := {| seg_name := 2; seg_active := true;  seg_inputs := [-2] |} in
  seg_sum a = 2 /\ seg_sum b = -2 /\ total [a; b] = 0.
Proof.
  repeat split.
Qed.
