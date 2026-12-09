-- 独立短练习 024 · 成员判断（list_member）
-- 自包含 Init-only 练习；由 generate_exercises.py 生成，请勿手改。

def listMember : List Nat → Nat → Bool
  | [], _ => false
  | head :: tail, target => head == target || listMember tail target

#guard listMember [1, 2, 3] 2 == true
#guard listMember [1, 2, 3] 9 == false
