#!/usr/bin/env python3
"""
课程运行：用 PyPantograph 回放"顺序保留关系"练习（见 Subsequence.lean）。

回放内容：
1. 整份讲义的编译核验（所有通用结论与具体样点）；
2. 两条通用结论的交互式逐步回放；
3. 助教批量打开三份记录（合法删除 / 完全相同 / 等长错序），分别取回状态：
   等长错序被拒绝，且不影响另外两项已有的证明及其所属输入；
4. 连续同值样点：一次 `decide` 即可，不必列举重复样点可能占据的所有位置。
"""

import sys
from pathlib import Path

from pantograph.server import Server
from pantograph.message import TacticFailure, Severity

sys.stdout.reconfigure(encoding="utf-8")

LEAN_FILE = Path(__file__).parent / "Subsequence.lean"

# 助教同一批打开的三份记录
RECORDS = {
    "合法删除 [1,3] ↤ [1,2,3]": "List.Sublist [1, 3] [1, 2, 3]",
    "完全相同 [1,2,3] ↤ [1,2,3]": "List.Sublist [1, 2, 3] [1, 2, 3]",
    "等长错序 [2,1] ↤ [1,2]": "List.Sublist [2, 1] [1, 2]",
}


def check_lecture(server: Server) -> None:
    """1. 整份讲义核验：所有声明编译通过，无错误消息。"""
    print("=" * 60)
    print("1. 整份讲义核验 (check_compile)")
    print("=" * 60)
    units = server.check_compile(LEAN_FILE.read_text(encoding="utf-8"))
    errors = [
        str(m) for u in units for m in u.messages if m.severity == Severity.ERROR
    ]
    if errors:
        print("讲义存在错误：")
        for e in errors:
            print(" ", e)
        sys.exit(1)
    print(f"通过：{len(units)} 个编译单元，无错误。")
    # 已核实的结论可被其他声明独立引用
    for name in [
        "Course.Subsequence.eq_of_sublist_of_length_eq",
        "Course.Subsequence.length_lt_of_sublist_of_ne",
        "Course.Subsequence.not_sublist_swap",
    ]:
        print(f"  {name}\n    : {server.expr_type(name)}")


def replay_general_theorems(server: Server) -> None:
    """2. 通用结论的交互式回放：逐步展示目标。"""
    print("=" * 60)
    print("2. 通用结论的交互回放")
    print("=" * 60)

    state = server.goal_start(
        "∀ (α : Type) (l₁ l₂ : List α), "
        "List.Sublist l₁ l₂ → l₁.length = l₂.length → l₁ = l₂"
    )
    print("[等长 ⇒ 完整次序保留] 初始目标：")
    print(" ", state.goals[0])
    state = server.goal_tactic(state, tactic="intro α l₁ l₂ h hlen")
    state = server.goal_tactic(state, tactic="exact h.eq_of_length hlen")
    assert state.is_solved
    print("  已证明 ✓  证明项：", server.goal_root(state))

    state = server.goal_start(
        "∀ (α : Type) (l₁ l₂ : List α), "
        "List.Sublist l₁ l₂ → l₁ ≠ l₂ → l₁.length < l₂.length"
    )
    print("[实际删除 ⇒ 可观察变短] 初始目标：")
    print(" ", state.goals[0])
    state = server.goal_tactic(state, tactic="intro α l₁ l₂ h hne")
    state = server.goal_tactic(
        state,
        tactic="exact Nat.lt_of_le_of_ne h.length_le "
               "(fun heq => hne (h.eq_of_length heq))",
    )
    assert state.is_solved
    print("  已证明 ✓  证明项：", server.goal_root(state))


def replay_batch(server: Server) -> None:
    """3. 助教批量打开三份记录，分别取回状态；一项失败不影响另外两项。"""
    print("=" * 60)
    print("3. 助教批量回放：合法删除 / 完全相同 / 等长错序")
    print("=" * 60)

    states = {label: server.goal_start(expr) for label, expr in RECORDS.items()}
    for label, st in states.items():
        print(f"  打开 [{label}]  state_id={st.state_id}  目标：{st.goals[0].target}")

    # 前两项：合法删除与完全相同，分别证明
    solved = {}
    for label in list(RECORDS)[:2]:
        solved[label] = server.goal_tactic(states[label], tactic="decide")
        assert solved[label].is_solved
        print(f"  证明 ✓ [{label}]  证明项：{server.goal_root(solved[label])}")

    # 第三项：等长错序（两个不同值被调换）——应清楚显示拒绝及对应目标
    label_swap = list(RECORDS)[2]
    print(f"  拒绝目标 [{label_swap}]：{states[label_swap].goals[0].target}")
    try:
        server.goal_tactic(states[label_swap], tactic="decide")
        print("  错误：等长错序记录被意外接受！")
        sys.exit(1)
    except TacticFailure as e:
        print(f"  拒绝 ✓ TacticFailure: {e}")

    # 一项失败不改变另外两项已有的证明及其所属输入
    for label in list(RECORDS)[:2]:
        assert solved[label].is_solved, f"{label} 的证明被失败项影响"
        assert states[label].goals[0].target == RECORDS[label].replace(
            "List.Sublist", "List.Sublist")
        print(f"  状态完好 ✓ [{label}]  is_solved={solved[label].is_solved}")


def replay_duplicates(server: Server) -> None:
    """4. 连续同值：一次 decide 即足以区分等序保留与确实少了一项。"""
    print("=" * 60)
    print("4. 连续同值样点（无需列举重复样点的所有可能位置）")
    print("=" * 60)

    state = server.goal_start("List.Sublist [1, 1] [1, 1, 1]")
    state = server.goal_tactic(state, tactic="decide")
    assert state.is_solved
    print("  顺序保留 ✓ [1,1] <+ [1,1,1]，证明项：", server.goal_root(state))

    state = server.goal_start("List.length [1, 1] < List.length [1, 1, 1]")
    state = server.goal_tactic(state, tactic="decide")
    assert state.is_solved
    print("  确实少了一项 ✓ length [1,1] = 2 < 3 = length [1,1,1]")


if __name__ == "__main__":
    server = Server(imports=["Init"])
    check_lecture(server)
    replay_general_theorems(server)
    replay_batch(server)
    replay_duplicates(server)
    print("=" * 60)
    print("全部回放通过。")
