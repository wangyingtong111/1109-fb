-- 补完参考 · 为练习 00 补一条短的终止引理。
--
-- 命题类型与入口保持不变：
--   chainTraverse : Chain → List Nat
-- 变化只有两处：新增 `chain_cons_sizeOf_tail` 引理，
-- 以及 `decreasing_by` 改为引用该引理。
-- 随后独立小调用算出样本 [1, 2, 3]，并通过 #guard / example 核验。

inductive Chain where
  | nil : Chain
  | cons : Nat → Chain → Chain

theorem chain_cons_sizeOf_tail (n : Nat) (rest : Chain) :
    sizeOf rest < sizeOf (Chain.cons n rest) := by
  simp_wf
  omega

def chainTraverse : Chain → List Nat
  | .nil => []
  | .cons n rest => n :: chainTraverse rest
termination_by chain => sizeOf chain
decreasing_by
  exact chain_cons_sizeOf_tail n rest

#eval chainTraverse (Chain.cons 1 (Chain.cons 2 (Chain.cons 3 Chain.nil)))

#guard chainTraverse (Chain.cons 1 (Chain.cons 2 Chain.nil)) == [1, 2]

example : chainTraverse (Chain.cons 1 (Chain.cons 2 Chain.nil)) = [1, 2] := by
  simp [chainTraverse]
