import Init.Data.List.Basic

/-
样本 2：引入更强的额外条件（命题被弱化）。

在 `map_append` 上新增显式前提 `(hne : l1 ≠ [])`。
文件本身仍能通过 Lean 检查（`nil` 分支用 `contradiction` 处理），
但引理的适用范围缩小：旧调用在 `l1 = []` 时无法再提供该前提。

对外契约变化类别：*前提契约（hypothesis contract）增强*——
调用者必须额外证明 `l1 ≠ []`，原有的无前提调用签名失效。
-/

theorem list_map_map {α β γ : Type} (f : α → β) (g : β → γ) (l : List α) :
    (l.map f).map g = l.map (fun x => g (f x)) := by
  induction l with
  | nil => rfl
  | cons head tail ih => simp [ih]

/-- 强化版：多了 `hne : l1 ≠ []`。 -/
theorem map_append {α β : Type} (f : α → β) (l1 l2 : List α)
    (hne : l1 ≠ []) :
    (l1 ++ l2).map f = l1.map f ++ l2.map f := by
  induction l1 with
  | nil => contradiction
  | cons head tail ih => simp [ih]

def foldThreshold (l : List Nat) (base : Nat := 1) : Nat :=
  l.foldl (fun acc x => acc + x) base

theorem foldThreshold_default (l : List Nat) :
    foldThreshold l = l.foldl (fun acc x => acc + x) 1 :=
  rfl
