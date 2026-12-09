-- 独立短练习 003 · 自然数求和（sum_up_to）
-- 自包含 Init-only 练习；由 generate_exercises.py 生成，请勿手改。

def sumUpTo : Nat → Nat
  | 0 => 0
  | n + 1 => n + 1 + sumUpTo n

#guard sumUpTo 100 == 5050
