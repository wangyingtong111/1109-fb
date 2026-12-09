-- 练习 01 · 对照练习：同样是递归遍历 Chain 求和，
-- 但 cons 分支的返回表达式真的缺了一块（占位符 `_` 没有值）。
--
-- 这不是终止义务：编译器给出的是 “don't know how to synthesize
-- placeholder”，定位在缺失的返回值 `_` 上。
-- 在练习 00 被补完的整个过程中，本文件必须保持同样的失败状态。

inductive Chain where
  | nil : Chain
  | cons : Nat → Chain → Chain

def chainSum : Chain → Nat
  | .nil => 0
  | .cons n rest => chainSum rest + _
