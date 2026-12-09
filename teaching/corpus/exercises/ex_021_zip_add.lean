-- 独立短练习 021 · 逐位相加（zip_add）
-- 自包含 Init-only 练习；由 generate_exercises.py 生成，请勿手改。

def zipAdd : List Nat → List Nat → List Nat
  | [], _ => []
  | _, [] => []
  | h1 :: t1, h2 :: t2 => (h1 + h2) :: zipAdd t1 t2

#guard zipAdd [1, 2, 3] [4, 5, 6] == [5, 7, 9]
