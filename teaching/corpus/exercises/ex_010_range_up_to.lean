-- 独立短练习 010 · 生成区间表（range_up_to）
-- 自包含 Init-only 练习；由 generate_exercises.py 生成，请勿手改。

def rangeUpTo : Nat → List Nat
  | 0 => []
  | n + 1 => rangeUpTo n ++ [n]

#guard rangeUpTo 4 == [0, 1, 2, 3]
