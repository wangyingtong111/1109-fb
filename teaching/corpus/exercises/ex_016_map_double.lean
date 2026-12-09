-- 独立短练习 016 · 列表映射翻倍（map_double）
-- 自包含 Init-only 练习；由 generate_exercises.py 生成，请勿手改。

def mapDouble : List Nat → List Nat
  | [] => []
  | head :: tail => (2 * head) :: mapDouble tail

#guard mapDouble [1, 2, 3] == [2, 4, 6]
