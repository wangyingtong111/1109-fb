import Init.Data.List.Basic

/-
样本 5（备用）：默认参数“类型保持、值改变”。

`foldThreshold` 的 `base` 仍是 `Nat`，但默认值由 `1` 改为 `2`。
Lean 不会报错，类型检查也看不出差别，
然而任何依赖默认值的旧调用（省略 `base`）都会在运行/证明层面得到不同结果。

对外契约变化类别：*默认参数值契约（default argument value）变化*。
注意：`foldThreshold_default` 也必须同步改写，否则文件本身就无法通过检查。
-/

theorem list_map_map {α β γ : Type} (f : α → β) (g : β → γ) (l : List α) :
    (l.map f).map g = l.map (fun x => g (f x)) := by
  induction l with
  | nil => rfl
  | cons head tail ih => simp [ih]

theorem map_append {α β : Type} (f : α → β) (l1 l2 : List α) :
    (l1 ++ l2).map f = l1.map f ++ l2.map f := by
  induction l1 with
  | nil => rfl
  | cons head tail ih => simp [ih]

/-- `base` 类型仍是 `Nat`，默认值从 `1` 改为 `2`。 -/
def foldThreshold (l : List Nat) (base : Nat := 2) : Nat :=
  l.foldl (fun acc x => acc + x) base
theorem foldThreshold_default (l : List Nat) :
    foldThreshold l = l.foldl (fun acc x => acc + x) 2 :=
  rfl
