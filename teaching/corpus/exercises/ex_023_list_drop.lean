-- 独立短练习 023 · 丢弃前 n 个（list_drop）
-- 自包含 Init-only 练习；由 generate_exercises.py 生成，请勿手改。

def listDrop : Nat → List Nat → List Nat
  | 0, list => list
  | _, [] => []
  | n + 1, _ :: tail => listDrop n tail

#guard listDrop 2 [1, 2, 3, 4] == [3, 4]
