-- 独立短练习 031 · 表达式求值（expr_eval）
-- 自包含 Init-only 练习；由 generate_exercises.py 生成，请勿手改。

inductive Expr where
  | val : Nat → Expr
  | add : Expr → Expr → Expr
  | mul : Expr → Expr → Expr

def exprEval : Expr → Nat
  | .val n => n
  | .add a b => exprEval a + exprEval b
  | .mul a b => exprEval a * exprEval b

#guard exprEval (Expr.add (Expr.val 2) (Expr.mul (Expr.val 3) (Expr.val 4))) == 14
