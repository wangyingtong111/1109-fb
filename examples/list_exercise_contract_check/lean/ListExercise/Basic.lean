import Init.Data.List.Basic

/-
# 列表遍历练习

练习只要求补齐一条带隐式参数的局部引理 `map_append`：
它的两个隐式参数 `{α β : Type}` 决定了后面显式参数 `f : α → β`
以及列表 `l1 l2 : List α` 的类型，是整条引理对外契约的一部分。

`list_map_map` 与 `foldThreshold` 是题目明确授权可以增加/使用的辅助声明。
-/

/-- 被授权的辅助引理：两次 `map` 融合。 -/
theorem list_map_map {α β γ : Type} (f : α → β) (g : β → γ) (l : List α) :
    (l.map f).map g = l.map (fun x => g (f x)) := by
  induction l with
  | nil => rfl
  | cons head tail ih => simp [ih]

/--
待补齐的局部引理（练习原命题）。

- 隐式参数：`{α β : Type}`，顺序固定，名字本身允许换。
- 显式参数：`(f : α → β) (l1 l2 : List α)`。
- 结论：`(l1 ++ l2).map f = l1.map f ++ l2.map f`。
-/
theorem map_append {α β : Type} (f : α → β) (l1 l2 : List α) :
    (l1 ++ l2).map f = l1.map f ++ l2.map f := by
  induction l1 with
  | nil => rfl
  | cons head tail ih => simp [ih]

/--
带默认参数的辅助定义。
`base` 的类型固定为 `Nat`，默认值是练习对外行为的一部分。
-/
def foldThreshold (l : List Nat) (base : Nat := 1) : Nat :=
  l.foldl (fun acc x => acc + x) base

/-- 旧调用样本依赖 `foldThreshold` 的默认值 `1`。 -/
theorem foldThreshold_default (l : List Nat) :
    foldThreshold l = l.foldl (fun acc x => acc + x) 1 :=
  rfl
