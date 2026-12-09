-- 独立短练习 004 · 自然数翻倍（nat_double）
-- 自包含 Init-only 练习；由 generate_exercises.py 生成，请勿手改。

def natDouble : Nat → Nat
  | 0 => 0
  | n + 1 => natDouble n + 2

#guard natDouble 7 == 14
