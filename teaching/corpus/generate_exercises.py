"""Generate the dozens of independent short teaching exercises.

Each emitted ``ex_NNN_slug.lean`` is a self-contained, Init-only Lean 4
exercise.  The batch checker drives all of them through ONE persistent
Pantograph REPL, so regenerating the corpus is reproducible and the exercise
set stays small and uniform.

Run:  python teaching/corpus/generate_exercises.py
"""
from __future__ import annotations

from pathlib import Path


HERE = Path(__file__).resolve().parent
OUT = HERE / "exercises"


# (slug, Chinese title, Lean body).  Every body is expected to compile cleanly
# under Lean 4.33 with only the prelude/Init imports.
EXERCISES: list[tuple[str, str, str]] = [
    ("factorial", "阶乘", """\
def factorial : Nat → Nat
  | 0 => 1
  | n + 1 => (n + 1) * factorial n

#guard factorial 5 == 120
"""),
    ("fibonacci", "斐波那契", """\
def fib : Nat → Nat
  | 0 => 0
  | 1 => 1
  | n + 2 => fib n + fib (n + 1)

#guard fib 10 == 55
"""),
    ("sum_up_to", "自然数求和", """\
def sumUpTo : Nat → Nat
  | 0 => 0
  | n + 1 => n + 1 + sumUpTo n

#guard sumUpTo 100 == 5050
"""),
    ("nat_double", "自然数翻倍", """\
def natDouble : Nat → Nat
  | 0 => 0
  | n + 1 => natDouble n + 2

#guard natDouble 7 == 14
"""),
    ("power_two", "二的幂", """\
def powerTwo : Nat → Nat
  | 0 => 1
  | n + 1 => 2 * powerTwo n

#guard powerTwo 10 == 1024
"""),
    ("countdown_list", "倒数成表", """\
def countdownList : Nat → List Nat
  | 0 => []
  | n + 1 => n :: countdownList n

#guard countdownList 3 == [2, 1, 0]
"""),
    ("repeat_value", "重复取值", """\
def repeatValue : Nat → Nat → List Nat
  | 0, _ => []
  | n + 1, value => value :: repeatValue n value

#guard repeatValue 3 7 == [7, 7, 7]
"""),
    ("is_even", "判断偶数", """\
def isEven : Nat → Bool
  | 0 => true
  | n + 1 => !isEven n

#guard isEven 4 == true
#guard isEven 5 == false
"""),
    ("is_odd", "判断奇数", """\
def isOdd : Nat → Bool
  | 0 => false
  | n + 1 => !isOdd n

#guard isOdd 4 == false
#guard isOdd 5 == true
"""),
    ("range_up_to", "生成区间表", """\
def rangeUpTo : Nat → List Nat
  | 0 => []
  | n + 1 => rangeUpTo n ++ [n]

#guard rangeUpTo 4 == [0, 1, 2, 3]
"""),
    ("triangular", "三角形数", """\
def triangular : Nat → Nat
  | 0 => 0
  | n + 1 => triangular n + (n + 1)

#guard triangular 12 == 78
"""),
    ("nat_mul", "递归乘法", """\
def natMul : Nat → Nat → Nat
  | _, 0 => 0
  | a, b + 1 => natMul a b + a

#guard natMul 6 7 == 42
"""),
    ("list_sum", "列表求和", """\
def listSum : List Nat → Nat
  | [] => 0
  | head :: tail => head + listSum tail

#guard listSum [1, 2, 3, 4] == 10
"""),
    ("list_length", "多态列表长度", """\
def listLength {α : Type} : List α → Nat
  | [] => 0
  | _ :: tail => listLength tail + 1

#guard listLength [1, 2, 3] == 3
#guard listLength ([] : List Nat) == 0
"""),
    ("list_reverse", "列表反转", """\
def listReverse : List Nat → List Nat
  | [] => []
  | head :: tail => listReverse tail ++ [head]

#guard listReverse [1, 2, 3] == [3, 2, 1]
"""),
    ("map_double", "列表映射翻倍", """\
def mapDouble : List Nat → List Nat
  | [] => []
  | head :: tail => (2 * head) :: mapDouble tail

#guard mapDouble [1, 2, 3] == [2, 4, 6]
"""),
    ("filter_even", "筛选偶数", """\
def filterEven : List Nat → List Nat
  | [] => []
  | head :: tail =>
    if head % 2 == 0 then head :: filterEven tail else filterEven tail

#guard filterEven [1, 2, 3, 4, 5] == [2, 4]
"""),
    ("concat_lists", "拼接列表的列表", """\
def concatLists : List (List Nat) → List Nat
  | [] => []
  | head :: rest => head ++ concatLists rest

#guard concatLists [[1, 2], [3], [4, 5]] == [1, 2, 3, 4, 5]
"""),
    ("list_max", "列表最大值", """\
def listMax : List Nat → Nat
  | [] => 0
  | head :: tail => max head (listMax tail)

#guard listMax [3, 9, 2, 7] == 9
"""),
    ("list_count", "统计出现次数", """\
def listCount : List Nat → Nat → Nat
  | [], _ => 0
  | head :: tail, target => (if head == target then 1 else 0) + listCount tail target

#guard listCount [1, 2, 1, 3, 1] 1 == 3
"""),
    ("zip_add", "逐位相加", """\
def zipAdd : List Nat → List Nat → List Nat
  | [], _ => []
  | _, [] => []
  | h1 :: t1, h2 :: t2 => (h1 + h2) :: zipAdd t1 t2

#guard zipAdd [1, 2, 3] [4, 5, 6] == [5, 7, 9]
"""),
    ("list_take", "取前 n 个", """\
def listTake : Nat → List Nat → List Nat
  | 0, _ => []
  | _, [] => []
  | n + 1, head :: tail => head :: listTake n tail

#guard listTake 2 [1, 2, 3] == [1, 2]
"""),
    ("list_drop", "丢弃前 n 个", """\
def listDrop : Nat → List Nat → List Nat
  | 0, list => list
  | _, [] => []
  | n + 1, _ :: tail => listDrop n tail

#guard listDrop 2 [1, 2, 3, 4] == [3, 4]
"""),
    ("list_member", "成员判断", """\
def listMember : List Nat → Nat → Bool
  | [], _ => false
  | head :: tail, target => head == target || listMember tail target

#guard listMember [1, 2, 3] 2 == true
#guard listMember [1, 2, 3] 9 == false
"""),
    ("list_head_default", "带默认值的表头", """\
def listHeadDefault : List Nat → Nat → Nat
  | [], fallback => fallback
  | head :: _, _ => head

#guard listHeadDefault [5, 6] 0 == 5
#guard listHeadDefault [] 9 == 9
"""),
    ("chain_to_list", "Chain 遍历成表", """\
inductive Chain where
  | nil : Chain
  | cons : Nat → Chain → Chain

def chainToList : Chain → List Nat
  | .nil => []
  | .cons head tail => head :: chainToList tail

#guard chainToList (Chain.cons 1 (Chain.cons 2 Chain.nil)) == [1, 2]
"""),
    ("tree_leaves", "二叉树叶子数", """\
inductive Tree where
  | leaf : Nat → Tree
  | node : Tree → Tree → Tree

def treeLeaves : Tree → Nat
  | .leaf _ => 1
  | .node left right => treeLeaves left + treeLeaves right

#guard treeLeaves (Tree.node (Tree.leaf 1) (Tree.leaf 2)) == 2
"""),
    ("tree_depth", "二叉树深度", """\
inductive Tree where
  | leaf : Nat → Tree
  | node : Tree → Tree → Tree

def treeDepth : Tree → Nat
  | .leaf _ => 1
  | .node left right => 1 + max (treeDepth left) (treeDepth right)

#guard treeDepth (Tree.node (Tree.leaf 1) (Tree.node (Tree.leaf 2) (Tree.leaf 3))) == 3
"""),
    ("tree_leaf_sum", "叶子数值求和", """\
inductive Tree where
  | leaf : Nat → Tree
  | node : Tree → Tree → Tree

def treeLeafSum : Tree → Nat
  | .leaf value => value
  | .node left right => treeLeafSum left + treeLeafSum right

#guard treeLeafSum (Tree.node (Tree.leaf 1) (Tree.node (Tree.leaf 2) (Tree.leaf 3))) == 6
"""),
    ("tree_inorder", "中序遍历", """\
inductive Tree where
  | leaf : Nat → Tree
  | node : Tree → Tree → Tree

def treeInorder : Tree → List Nat
  | .leaf value => [value]
  | .node left right => treeInorder left ++ treeInorder right

#guard treeInorder (Tree.node (Tree.leaf 1) (Tree.node (Tree.leaf 2) (Tree.leaf 3))) == [1, 2, 3]
"""),
    ("expr_eval", "表达式求值", """\
inductive Expr where
  | val : Nat → Expr
  | add : Expr → Expr → Expr
  | mul : Expr → Expr → Expr

def exprEval : Expr → Nat
  | .val n => n
  | .add a b => exprEval a + exprEval b
  | .mul a b => exprEval a * exprEval b

#guard exprEval (Expr.add (Expr.val 2) (Expr.mul (Expr.val 3) (Expr.val 4))) == 14
"""),
    ("expr_size", "表达式节点数", """\
inductive Expr where
  | val : Nat → Expr
  | add : Expr → Expr → Expr
  | mul : Expr → Expr → Expr

def exprSize : Expr → Nat
  | .val _ => 1
  | .add a b => 1 + exprSize a + exprSize b
  | .mul a b => 1 + exprSize a + exprSize b

#guard exprSize (Expr.add (Expr.val 2) (Expr.mul (Expr.val 3) (Expr.val 4))) == 5
"""),
    ("option_double", "Option 映射", """\
def optionDouble : Option Nat → Option Nat
  | none => none
  | some n => some (2 * n)

#guard optionDouble (some 4) == some 8
#guard optionDouble none == none
"""),
    ("tree_mirror", "二叉树镜像", """\
inductive Tree where
  | leaf : Nat → Tree
  | node : Tree → Tree → Tree

def treeMirror : Tree → Tree
  | .leaf n => Tree.leaf n
  | .node left right => Tree.node (treeMirror right) (treeMirror left)

def treeLeaves : Tree → Nat
  | .leaf _ => 1
  | .node left right => treeLeaves left + treeLeaves right

#guard treeLeaves (treeMirror (Tree.node (Tree.leaf 1) (Tree.leaf 2))) == 2
"""),
    ("chain_map", "Chain 高阶映射", """\
inductive Chain where
  | nil : Chain
  | cons : Nat → Chain → Chain

def chainMap (f : Nat → Nat) : Chain → Chain
  | .nil => Chain.nil
  | .cons head tail => Chain.cons (f head) (chainMap f tail)

def chainToList : Chain → List Nat
  | .nil => []
  | .cons head tail => head :: chainToList tail

#guard chainToList (chainMap (fun n => n * n) (Chain.cons 1 (Chain.cons 2 Chain.nil))) == [1, 4]
"""),
    ("chain_length", "Chain 长度", """\
inductive Chain where
  | nil : Chain
  | cons : Nat → Chain → Chain

def chainLength : Chain → Nat
  | .nil => 0
  | .cons _ tail => chainLength tail + 1

#guard chainLength (Chain.cons 1 (Chain.cons 2 (Chain.cons 3 Chain.nil))) == 3
"""),
    ("chains_flatten", "Chain 列表展平", """\
inductive Chain where
  | nil : Chain
  | cons : Nat → Chain → Chain

def chainToList : Chain → List Nat
  | .nil => []
  | .cons head tail => head :: chainToList tail

def chainsFlatten : List Chain → List Nat
  | [] => []
  | chain :: rest => chainToList chain ++ chainsFlatten rest

#guard chainsFlatten [Chain.cons 1 Chain.nil, Chain.cons 2 (Chain.cons 3 Chain.nil)] == [1, 2, 3]
"""),
    ("option_sum", "Option 列表求和", """\
def optionSum : List (Option Nat) → Nat
  | [] => 0
  | none :: rest => optionSum rest
  | some n :: rest => n + optionSum rest

#guard optionSum [some 1, none, some 2] == 3
"""),
    ("theorem_add_zero", "引理：加零", """\
theorem addZeroRight (n : Nat) : n + 0 = n := by
  simp
"""),
    ("theorem_double", "引理：二倍", """\
theorem doubleIsAdd (n : Nat) : 2 * n = n + n := by
  omega
"""),
    ("factorial_decide", "判定阶乘", """\
def smallFactorial : Nat → Nat
  | 0 => 1
  | n + 1 => (n + 1) * smallFactorial n

theorem smallFactorial_5 : smallFactorial 5 = 120 := by
  decide
"""),
    ("chain_sum_decide", "判定遍历求和", """\
inductive Chain where
  | nil : Chain
  | cons : Nat → Chain → Chain

def chainSum : Chain → Nat
  | .nil => 0
  | .cons head tail => head + chainSum tail

theorem chainSum_sample :
    chainSum (Chain.cons 1 (Chain.cons 2 (Chain.cons 3 Chain.nil))) = 6 := by
  decide
"""),
]


def render(index: int, slug: str, title: str, body: str) -> str:
    return (
        f"-- 独立短练习 {index:03d} · {title}（{slug}）\n"
        "-- 自包含 Init-only 练习；由 generate_exercises.py 生成，请勿手改。\n\n"
        f"{body if body.endswith(chr(10)) else body + chr(10)}"
    )


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for index, (slug, title, body) in enumerate(EXERCISES, start=1):
        path = OUT / f"ex_{index:03d}_{slug}.lean"
        path.write_text(render(index, slug, title, body), encoding="utf-8")
    print(f"wrote {len(EXERCISES)} exercises to {OUT}")


if __name__ == "__main__":
    main()
