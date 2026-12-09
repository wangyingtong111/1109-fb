-- 独立短练习 009 · 判断奇数（is_odd）
-- 自包含 Init-only 练习；由 generate_exercises.py 生成，请勿手改。

def isOdd : Nat → Bool
  | 0 => false
  | n + 1 => !isOdd n

#guard isOdd 4 == false
#guard isOdd 5 == true
