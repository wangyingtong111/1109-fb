-- 组练习 · 同一个文件里的相邻声明，支持按声明单独检查。
--
-- chainTraverse：主样本，终止理由缺最后一步（本文件中唯一失败的体）。
-- chainLength  ：相邻的递归成功体，终止证明完整。
-- countdown    ：另一个相邻声明，直接使用 Nat 的结构递归。

inductive Chain where
  | nil : Chain
  | cons : Nat → Chain → Chain

def chainTraverse : Chain → List Nat
  | .nil => []
  | .cons n rest => n :: chainTraverse rest
termination_by chain => sizeOf chain
decreasing_by
  simp_wf

def chainLength : Chain → Nat
  | .nil => 0
  | .cons _ rest => chainLength rest + 1
termination_by chain => sizeOf chain
decreasing_by
  all_goals (simp_wf; omega)

def countdown : Nat → List Nat
  | 0 => []
  | n + 1 => n :: countdown n
