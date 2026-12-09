-- 独立短练习 029 · 叶子数值求和（tree_leaf_sum）
-- 自包含 Init-only 练习；由 generate_exercises.py 生成，请勿手改。

inductive Tree where
  | leaf : Nat → Tree
  | node : Tree → Tree → Tree

def treeLeafSum : Tree → Nat
  | .leaf value => value
  | .node left right => treeLeafSum left + treeLeafSum right

#guard treeLeafSum (Tree.node (Tree.leaf 1) (Tree.node (Tree.leaf 2) (Tree.leaf 3))) == 6
