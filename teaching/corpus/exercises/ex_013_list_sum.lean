-- 独立短练习 013 · 列表求和（list_sum）
-- 自包含 Init-only 练习；由 generate_exercises.py 生成，请勿手改。

def listSum : List Nat → Nat
  | [] => 0
  | head :: tail => head + listSum tail

#guard listSum [1, 2, 3, 4] == 10
