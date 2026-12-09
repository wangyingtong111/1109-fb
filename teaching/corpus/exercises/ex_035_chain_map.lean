-- 独立短练习 035 · Chain 高阶映射（chain_map）
-- 自包含 Init-only 练习；由 generate_exercises.py 生成，请勿手改。

inductive Chain where
  | nil : Chain
  | cons : Nat → Chain → Chain

def chainMap (f : Nat → Nat) : Chain → Chain
  | .nil => Chain.nil
  | .cons head tail => Chain.cons (f head) (chainMap f tail)

def chainToList : Chain → List Nat
  | .nil => []
  | .cons head tail => head :: chainToList tail

#guard chainToList (chainMap (fun n => n * n) (Chain.cons 1 (Chain.cons 2 Chain.nil))) == [1, 4]
