-- 独立短练习 005 · 二的幂（power_two）
-- 自包含 Init-only 练习；由 generate_exercises.py 生成，请勿手改。

def powerTwo : Nat → Nat
  | 0 => 1
  | n + 1 => 2 * powerTwo n

#guard powerTwo 10 == 1024
