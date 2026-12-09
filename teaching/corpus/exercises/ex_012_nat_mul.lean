-- 独立短练习 012 · 递归乘法（nat_mul）
-- 自包含 Init-only 练习；由 generate_exercises.py 生成，请勿手改。

def natMul : Nat → Nat → Nat
  | _, 0 => 0
  | a, b + 1 => natMul a b + a

#guard natMul 6 7 == 42
