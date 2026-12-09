-- 独立短练习 006 · 倒数成表（countdown_list）
-- 自包含 Init-only 练习；由 generate_exercises.py 生成，请勿手改。

def countdownList : Nat → List Nat
  | 0 => []
  | n + 1 => n :: countdownList n

#guard countdownList 3 == [2, 1, 0]
