Module First.

Inductive tree : Type :=
| first_leaf : tree
| first_node : forest -> tree
with forest : Type :=
| first_nil : forest
| first_cons : tree -> forest -> forest.

Scheme tree_mut_ind := Induction for tree Sort Prop
with forest_mut_ind := Induction for forest Sort Prop.

End First.

Module Second.

Inductive tree : Type :=
| second_leaf : tree
| second_node : tree -> tree.

End Second.
