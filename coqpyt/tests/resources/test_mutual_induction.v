Require Import Lia.

Inductive tree : Type :=
| Leaf : tree
| Node : forest -> tree
with forest : Type :=
| Nil : forest
| Cons : tree -> forest -> forest.

Scheme tree_mut_ind := Induction for tree Sort Prop
with forest_mut_ind := Induction for forest Sort Prop.

Fixpoint size_tree (t : tree) : nat :=
  match t with
  | Leaf => 1
  | Node f => S (size_forest f)
  end
with size_forest (f : forest) : nat :=
  match f with
  | Nil => 0
  | Cons t f => size_tree t + size_forest f
  end.

Lemma size_tree_positive : forall t, 0 < size_tree t.
Proof.
  induction t using tree_mut_ind
    with (P := fun t => 0 < size_tree t)
         (P0 := fun f => 0 <= size_forest f).
  - simpl; lia.
  - intros; simpl; lia.
  - simpl; lia.
  - intros; simpl; lia.
Qed.

Inductive wrap : Type :=
| Wrap : nat -> wrap.

Lemma wrap_nonnegative : forall w, match w with Wrap n => 0 <= n end.
Proof.
  intros [n]. lia.
Qed.
