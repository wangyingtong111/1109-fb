-- 反向练习 · 把主样本的终止条件（测度）故意写错成常量 0。
--
-- 验收要点：诊断定位必须仍然落在 chainTraverse 的失败分支
-- （`decreasing_by` / 递归 arm 那一行），而不能搬到同组中
-- chainLength、countdown 这两个成功体的位置上。

inductive Chain where
  | nil : Chain
  | cons : Nat → Chain → Chain

def chainTraverse : Chain → List Nat
  | .nil => []
  | .cons n rest => n :: chainTraverse rest
termination_by _chain => 0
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
