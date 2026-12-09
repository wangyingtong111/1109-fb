-- 独立短练习 036 · Chain 长度（chain_length）
-- 自包含 Init-only 练习；由 generate_exercises.py 生成，请勿手改。

inductive Chain where
  | nil : Chain
  | cons : Nat → Chain → Chain

def chainLength : Chain → Nat
  | .nil => 0
  | .cons _ tail => chainLength tail + 1

#guard chainLength (Chain.cons 1 (Chain.cons 2 (Chain.cons 3 Chain.nil))) == 3
