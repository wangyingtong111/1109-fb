-- 独立短练习 022 · 取前 n 个（list_take）
-- 自包含 Init-only 练习；由 generate_exercises.py 生成，请勿手改。

def listTake : Nat → List Nat → List Nat
  | 0, _ => []
  | _, [] => []
  | n + 1, head :: tail => head :: listTake n tail

#guard listTake 2 [1, 2, 3] == [1, 2]
