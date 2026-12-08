import Init.Data.List.Basic

/-
样本 3：交换两个有依赖关系的隐式参数。

把 `{α β : Type}` 改成 `{β α : Type}`。两个类型变量彼此没有直接依赖，
但后续的 `f : α → β` 与 `l1 l2 : List α` 同时依赖它们，
因此隐式参数的*位置顺序*是对外签名的一部分。

Lean 仍接受整个文件；命名实参调用 `(α := ...) (β := ...)` 不受影响，
但使用 `@map_append 类型A 类型B ...` 的旧式位置调用会把参数放反。

对外契约变化类别：*隐式参数顺序契约（implicit binder ordering）变化*。
-/

theorem list_map_map {α β γ : Type} (f : α → β) (g : β → γ) (l : List α) :
    (l.map f).map g = l.map (fun x => g (f x)) := by
  induction l with
  | nil => rfl
  | cons head tail ih => simp [ih]

/-- 隐式参数顺序由 `{α β}` 变为 `{β α}`。 -/
theorem map_append {β α : Type} (f : α → β) (l1 l2 : List α) :
    (l1 ++ l2).map f = l1.map f ++ l2.map f := by
  induction l1 with
  | nil => rfl
  | cons head tail ih => simp [ih]

def foldThreshold (l : List Nat) (base : Nat := 1) : Nat :=
  l.foldl (fun acc x => acc + x) base

theorem foldThreshold_default (l : List Nat) :
    foldThreshold l = l.foldl (fun acc x => acc + x) 1 :=
  rfl
