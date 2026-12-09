-- 独立短练习 032 · 表达式节点数（expr_size）
-- 自包含 Init-only 练习；由 generate_exercises.py 生成，请勿手改。

inductive Expr where
  | val : Nat → Expr
  | add : Expr → Expr → Expr
  | mul : Expr → Expr → Expr

def exprSize : Expr → Nat
  | .val _ => 1
  | .add a b => 1 + exprSize a + exprSize b
  | .mul a b => 1 + exprSize a + exprSize b

#guard exprSize (Expr.add (Expr.val 2) (Expr.mul (Expr.val 3) (Expr.val 4))) == 5
