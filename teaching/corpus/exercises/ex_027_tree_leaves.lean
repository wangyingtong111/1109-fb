-- 独立短练习 027 · 二叉树叶子数（tree_leaves）
-- 自包含 Init-only 练习；由 generate_exercises.py 生成，请勿手改。

inductive Tree where
  | leaf : Nat → Tree
  | node : Tree → Tree → Tree

def treeLeaves : Tree → Nat
  | .leaf _ => 1
  | .node left right => treeLeaves left + treeLeaves right

#guard treeLeaves (Tree.node (Tree.leaf 1) (Tree.leaf 2)) == 2
