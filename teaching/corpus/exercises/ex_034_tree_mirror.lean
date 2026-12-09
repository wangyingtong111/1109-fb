-- 独立短练习 034 · 二叉树镜像（tree_mirror）
-- 自包含 Init-only 练习；由 generate_exercises.py 生成，请勿手改。

inductive Tree where
  | leaf : Nat → Tree
  | node : Tree → Tree → Tree

def treeMirror : Tree → Tree
  | .leaf n => Tree.leaf n
  | .node left right => Tree.node (treeMirror right) (treeMirror left)

def treeLeaves : Tree → Nat
  | .leaf _ => 1
  | .node left right => treeLeaves left + treeLeaves right

#guard treeLeaves (treeMirror (Tree.node (Tree.leaf 1) (Tree.leaf 2))) == 2
