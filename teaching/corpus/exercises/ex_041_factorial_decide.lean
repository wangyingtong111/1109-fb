-- 独立短练习 041 · 判定阶乘（factorial_decide）
-- 自包含 Init-only 练习；由 generate_exercises.py 生成，请勿手改。

def smallFactorial : Nat → Nat
  | 0 => 1
  | n + 1 => (n + 1) * smallFactorial n

theorem smallFactorial_5 : smallFactorial 5 = 120 := by
  decide
