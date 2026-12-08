import ListExercise.Basic

/-
# 旧调用样本（位置式）

这些声明代表“下游拿原来的泛化结果做推导”的位置式调用方式，
不依赖隐式参数的具体名字，因此对纯绑定换名免疫。
检查器会把本文件去掉首行 import 后投递到每个补丁环境里，
比较它们在基线与各补丁下的检查结果。
-/

/-- 普通调用：隐式参数完全由 Lean 推断。 -/
theorem old_call_map_append (l1 l2 : List Nat) :
    (l1 ++ l2).map Nat.succ = l1.map Nat.succ ++ l2.map Nat.succ :=
  map_append Nat.succ l1 l2

def PredProp (n : Nat) : Prop := n = n

/--
旧式 `@` 位置调用：按声明顺序逐个提供隐式参数。
样本 3 交换隐式参数顺序后，这条调用会把 `Nat/Prop` 放反。
-/
theorem old_call_at_implicits :
    (l ++ [1] : List Nat).map PredProp =
      (l.map PredProp) ++ ([1].map PredProp) :=
  @map_append Nat Prop PredProp l [1]

/-- 空列表情形：样本 2 的额外前提 `l1 ≠ []` 在此无法成立。 -/
theorem old_call_empty_case (l2 : List Nat) :
    ([] ++ l2).map Nat.succ = ([] : List Nat).map Nat.succ ++ l2.map Nat.succ :=
  map_append Nat.succ [] l2

/--
依赖 `foldThreshold` 的默认值。
基线默认值为 `1` 时结果是 `7`；样本 5 改成 `2` 后同一命题变为假。
-/
theorem old_call_default_value : foldThreshold [1, 2, 3] = 7 := by decide
