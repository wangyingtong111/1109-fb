-- 独立短练习 008 · 判断偶数（is_even）
-- 自包含 Init-only 练习；由 generate_exercises.py 生成，请勿手改。

def isEven : Nat → Bool
  | 0 => true
  | n + 1 => !isEven n

#guard isEven 4 == true
#guard isEven 5 == false
