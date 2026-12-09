-- 独立短练习 026 · Chain 遍历成表（chain_to_list）
-- 自包含 Init-only 练习；由 generate_exercises.py 生成，请勿手改。

inductive Chain where
  | nil : Chain
  | cons : Nat → Chain → Chain

def chainToList : Chain → List Nat
  | .nil => []
  | .cons head tail => head :: chainToList tail

#guard chainToList (Chain.cons 1 (Chain.cons 2 Chain.nil)) == [1, 2]
