-- 独立短练习 019 · 列表最大值（list_max）
-- 自包含 Init-only 练习；由 generate_exercises.py 生成，请勿手改。

def listMax : List Nat → Nat
  | [] => 0
  | head :: tail => max head (listMax tail)

#guard listMax [3, 9, 2, 7] == 9
