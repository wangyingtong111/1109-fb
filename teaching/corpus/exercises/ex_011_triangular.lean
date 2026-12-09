-- 独立短练习 011 · 三角形数（triangular）
-- 自包含 Init-only 练习；由 generate_exercises.py 生成，请勿手改。

def triangular : Nat → Nat
  | 0 => 0
  | n + 1 => triangular n + (n + 1)

#guard triangular 12 == 78
