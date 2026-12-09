-- 独立短练习 042 · 判定遍历求和（chain_sum_decide）
-- 自包含 Init-only 练习；由 generate_exercises.py 生成，请勿手改。

inductive Chain where
  | nil : Chain
  | cons : Nat → Chain → Chain

def chainSum : Chain → Nat
  | .nil => 0
  | .cons head tail => head + chainSum tail

theorem chainSum_sample :
    chainSum (Chain.cons 1 (Chain.cons 2 (Chain.cons 3 Chain.nil))) = 6 := by
  decide
