-- 独立短练习 025 · 带默认值的表头（list_head_default）
-- 自包含 Init-only 练习；由 generate_exercises.py 生成，请勿手改。

def listHeadDefault : List Nat → Nat → Nat
  | [], fallback => fallback
  | head :: _, _ => head

#guard listHeadDefault [5, 6] 0 == 5
#guard listHeadDefault [] 9 == 9
