-- 独立短练习 007 · 重复取值（repeat_value）
-- 自包含 Init-only 练习；由 generate_exercises.py 生成，请勿手改。

def repeatValue : Nat → Nat → List Nat
  | 0, _ => []
  | n + 1, value => value :: repeatValue n value

#guard repeatValue 3 7 == [7, 7, 7]
