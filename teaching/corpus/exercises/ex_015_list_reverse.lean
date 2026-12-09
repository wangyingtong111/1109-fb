-- 独立短练习 015 · 列表反转（list_reverse）
-- 自包含 Init-only 练习；由 generate_exercises.py 生成，请勿手改。

def listReverse : List Nat → List Nat
  | [] => []
  | head :: tail => listReverse tail ++ [head]

#guard listReverse [1, 2, 3] == [3, 2, 1]
