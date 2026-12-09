-- 独立短练习 014 · 多态列表长度（list_length）
-- 自包含 Init-only 练习；由 generate_exercises.py 生成，请勿手改。

def listLength {α : Type} : List α → Nat
  | [] => 0
  | _ :: tail => listLength tail + 1

#guard listLength [1, 2, 3] == 3
#guard listLength ([] : List Nat) == 0
