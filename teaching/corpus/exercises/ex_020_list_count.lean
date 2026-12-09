-- 独立短练习 020 · 统计出现次数（list_count）
-- 自包含 Init-only 练习；由 generate_exercises.py 生成，请勿手改。

def listCount : List Nat → Nat → Nat
  | [], _ => 0
  | head :: tail, target => (if head == target then 1 else 0) + listCount tail target

#guard listCount [1, 2, 1, 3, 1] 1 == 3
