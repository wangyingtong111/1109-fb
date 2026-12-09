-- 独立短练习 028 · 二叉树深度（tree_depth）
-- 自包含 Init-only 练习；由 generate_exercises.py 生成，请勿手改。

inductive Tree where
  | leaf : Nat → Tree
  | node : Tree → Tree → Tree

def treeDepth : Tree → Nat
  | .leaf _ => 1
  | .node left right => 1 + max (treeDepth left) (treeDepth right)

#guard treeDepth (Tree.node (Tree.leaf 1) (Tree.node (Tree.leaf 2) (Tree.leaf 3))) == 3
