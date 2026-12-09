-- 独立短练习 017 · 筛选偶数（filter_even）
-- 自包含 Init-only 练习；由 generate_exercises.py 生成，请勿手改。

def filterEven : List Nat → List Nat
  | [] => []
  | head :: tail =>
    if head % 2 == 0 then head :: filterEven tail else filterEven tail

#guard filterEven [1, 2, 3, 4, 5] == [2, 4]
