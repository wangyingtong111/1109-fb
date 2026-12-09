-- 独立短练习 018 · 拼接列表的列表（concat_lists）
-- 自包含 Init-only 练习；由 generate_exercises.py 生成，请勿手改。

def concatLists : List (List Nat) → List Nat
  | [] => []
  | head :: rest => head ++ concatLists rest

#guard concatLists [[1, 2], [3], [4, 5]] == [1, 2, 3, 4, 5]
