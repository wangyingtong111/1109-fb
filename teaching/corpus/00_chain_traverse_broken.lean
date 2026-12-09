-- 练习 00 · 主样本：Chain 小遍历器（终止理由缺一步）
--
-- 场景：把一条 Chain 上的自然数逐个收集成 List Nat。
-- 函数本体的所有分支类型都是对的（两个分支都返回 List Nat），
-- 只有递归分支 `chainTraverse rest` 的终止证明在 `simp_wf` 之后
-- 还剩一个很短的算术目标没有闭合。
--
-- PyPantograph 诊断应当能从编译器消息中定出：
--   短目标：⊢ 0 < 1 + n
--   本地假设：n : Nat，rest : Chain
-- 作者只需补这一步（例如追加 `omega`，或新增一条短终止引理）。

inductive Chain where
  | nil : Chain
  | cons : Nat → Chain → Chain

def chainTraverse : Chain → List Nat
  | .nil => []
  | .cons n rest => n :: chainTraverse rest
termination_by chain => sizeOf chain
decreasing_by
  simp_wf
