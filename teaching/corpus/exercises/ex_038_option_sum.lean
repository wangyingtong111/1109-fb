-- 独立短练习 038 · Option 列表求和（option_sum）
-- 自包含 Init-only 练习；由 generate_exercises.py 生成，请勿手改。

def optionSum : List (Option Nat) → Nat
  | [] => 0
  | none :: rest => optionSum rest
  | some n :: rest => n + optionSum rest

#guard optionSum [some 1, none, some 2] == 3
