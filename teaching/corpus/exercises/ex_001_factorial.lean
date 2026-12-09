-- 独立短练习 001 · 阶乘（factorial）
-- 自包含 Init-only 练习；由 generate_exercises.py 生成，请勿手改。

def factorial : Nat → Nat
  | 0 => 1
  | n + 1 => (n + 1) * factorial n

#guard factorial 5 == 120
