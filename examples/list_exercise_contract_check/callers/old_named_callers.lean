import ListExercise.Basic

/-
# 命名实参旧调用样本

使用 `(α := ...) (β := ...)` 显式命名隐式参数。
这类调用把绑定名本身变成对外 API：

* 纯换名补丁会让本文件报 “Invalid argument name”，调用方需同步改名；
* 交换隐式参数顺序不影响命名实参，只要两个名字仍然存在。
-/

theorem old_named_call (l1 l2 : List Nat) :
    (l1 ++ l2).map Nat.succ = l1.map Nat.succ ++ l2.map Nat.succ :=
  map_append (α := Nat) (β := Nat) Nat.succ l1 l2
