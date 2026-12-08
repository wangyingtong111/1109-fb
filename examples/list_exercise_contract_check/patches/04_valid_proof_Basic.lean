import Init.Data.List.Basic

/-
样本 4：补全一条真正有效的证明。

命题与基线逐字一致，只把证明体写成完整、无 `sorry` 的版本，
并额外使用被授权的辅助引理 `list_map_map` 做一次下游推导自检。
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

/-- 用授权辅助引理验证补全后的 `map_append` 可以继续参与组合推导。 -/
theorem map_append_then_map {α β γ : Type} (f : α → β) (g : β → γ)
    (l1 l2 : List α) :
    ((l1 ++ l2).map f).map g =
      (l1.map f).map g ++ (l2.map f).map g := by
  calc
    ((l1 ++ l2).map f).map g
      = ((l1 ++ l2).map (fun x => g (f x))) := list_map_map f g (l1 ++ l2)
    _ = (l1.map (fun x => g (f x))) ++ (l2.map (fun x => g (f x))) := map_append _ l1 l2
    _ = (l1.map f).map g ++ (l2.map f).map g := by
      rw [list_map_map f g l1, list_map_map f g l2]

def foldThreshold (l : List Nat) (base : Nat := 1) : Nat :=
  l.foldl (fun acc x => acc + x) base

theorem foldThreshold_default (l : List Nat) :
    foldThreshold l = l.foldl (fun acc x => acc + x) 1 :=
  rfl
