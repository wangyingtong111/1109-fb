import Init.Data.List.Basic

/-
样本 1：只更换绑定名（显示形式变化）。

`α/β` 改成 `a/b`，归纳变量 `head/tail` 改成 `x/xs`，
引理名、参数顺序、类型与结论完全不变。
按练习规则“允许变量换名以及 Lean 认为等价的常规展开”，
该样本应继续满足原命题。
-/

/-- 被授权的辅助引理：仅更换绑定名。 -/
theorem list_map_map {a b c : Type} (f : a → b) (g : b → c) (l : List a) :
    (l.map f).map g = l.map (fun y => g (f y)) := by
  induction l with
  | nil => rfl
  | cons x xs ih => simp [ih]

/-- 练习原命题：隐式参数换名，但顺序与类型不变。 -/
theorem map_append {a b : Type} (f : a → b) (l1 l2 : List a) :
    (l1 ++ l2).map f = l1.map f ++ l2.map f := by
  induction l1 with
  | nil => rfl
  | cons x xs ih => simp [ih]

def foldThreshold (l : List Nat) (base : Nat := 1) : Nat :=
  l.foldl (fun acc x => acc + x) base

theorem foldThreshold_default (l : List Nat) :
    foldThreshold l = l.foldl (fun acc x => acc + x) 1 :=
  rfl
