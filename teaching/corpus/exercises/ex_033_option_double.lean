-- 独立短练习 033 · Option 映射（option_double）
-- 自包含 Init-only 练习；由 generate_exercises.py 生成，请勿手改。

def optionDouble : Option Nat → Option Nat
  | none => none
  | some n => some (2 * n)

#guard optionDouble (some 4) == some 8
#guard optionDouble none == none
