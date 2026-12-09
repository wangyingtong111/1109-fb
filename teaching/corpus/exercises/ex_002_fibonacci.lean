-- 独立短练习 002 · 斐波那契（fibonacci）
-- 自包含 Init-only 练习；由 generate_exercises.py 生成，请勿手改。

def fib : Nat → Nat
  | 0 => 0
  | 1 => 1
  | n + 2 => fib n + fib (n + 1)

#guard fib 10 == 55
