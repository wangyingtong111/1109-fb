-- 独立短练习 030 · 中序遍历（tree_inorder）
-- 自包含 Init-only 练习；由 generate_exercises.py 生成，请勿手改。

inductive Tree where
  | leaf : Nat → Tree
  | node : Tree → Tree → Tree

def treeInorder : Tree → List Nat
  | .leaf value => [value]
  | .node left right => treeInorder left ++ treeInorder right

#guard treeInorder (Tree.node (Tree.leaf 1) (Tree.node (Tree.leaf 2) (Tree.leaf 3))) == [1, 2, 3]
