-- 独立短练习 037 · Chain 列表展平（chains_flatten）
-- 自包含 Init-only 练习；由 generate_exercises.py 生成，请勿手改。

inductive Chain where
  | nil : Chain
  | cons : Nat → Chain → Chain

def chainToList : Chain → List Nat
  | .nil => []
  | .cons head tail => head :: chainToList tail

def chainsFlatten : List Chain → List Nat
  | [] => []
  | chain :: rest => chainToList chain ++ chainsFlatten rest

#guard chainsFlatten [Chain.cons 1 Chain.nil, Chain.cons 2 (Chain.cons 3 Chain.nil)] == [1, 2, 3]
