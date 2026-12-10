/-!
# 讲义：顺序保留关系与"同一次测量"

丢掉某些旧样点之后，剩余的样点为什么仍能用作同一次测量？
因为剩余样点与原记录之间满足**顺序保留关系** `List.Sublist`（显示为 `l₁ ⊆ l₂`）：
`l₁` 中的每个样点都按原来的先后次序出现在 `l₂` 中。

仅凭统计值（如长度、均值）无法确认这一点：

- 两个列表长度相等但次序不同（如 `[2, 1]` 与 `[1, 2]`），单看统计值常会误判为同一份记录；
- 重复样点（如 `[1, 1, 1]`）会使一次真实删除在短窗口里看起来没有影响。

旧练习只确认"长度没有增长"（`List.Sublist.length_le`），读者仍无法确定
整份顺序是否保留、以及是否真有样点丢掉。本讲义的通用结论补上这两点：

- `eq_of_sublist_of_length_eq`：顺序关系成立且长度相等 ⇒ 完整次序保留（两份记录完全相同）；
- `length_lt_of_sublist_of_ne`：顺序关系成立且确实不同 ⇒ 已经发生实际删除，可观察到变短。

空列表、尾部遗漏、连续同值三种情形都在原有关系 `List.Sublist` 下核验；
等长错序（两个不同值被调换）的样例被明确拒绝。
-/

namespace Course.Subsequence

/-- 等长 ⇒ 完整次序保留：
原先的顺序关系成立且两份记录长度相等时，`l₁` 与 `l₂` 完全相同。 -/
theorem eq_of_sublist_of_length_eq {α : Type} {l₁ l₂ : List α}
    (h : List.Sublist l₁ l₂) (hlen : l₁.length = l₂.length) : l₁ = l₂ :=
  h.eq_of_length hlen

/-- 实际删除 ⇒ 可观察变短：
顺序关系成立但两份记录不同时，一定已经发生实际删除，长度严格变短。 -/
theorem length_lt_of_sublist_of_ne {α : Type} {l₁ l₂ : List α}
    (h : List.Sublist l₁ l₂) (hne : l₁ ≠ l₂) : l₁.length < l₂.length :=
  Nat.lt_of_le_of_ne h.length_le (fun heq => hne (h.eq_of_length heq))

/-! ## 具体样点核验（均在原有关系 `List.Sublist` 下） -/

/-- 空列表：丢掉全部旧样点仍是合法删除。 -/
example : List.Sublist [] [1, 2, 3] := by decide

/-- 空列表：删除全部样点确实可观察到变短。 -/
example : ([] : List Nat).length < [1, 2, 3].length :=
  length_lt_of_sublist_of_ne (by decide) (by decide)

/-- 尾部遗漏：末尾样点被丢掉，剩余前缀仍保持原次序。 -/
example : List.Sublist [1, 2] [1, 2, 3] := by decide

/-- 尾部遗漏：真实删除可观察到变短。 -/
example : [1, 2].length < [1, 2, 3].length :=
  length_lt_of_sublist_of_ne (by decide) (by decide)

/-- 连续同值：重复样点使短窗口看似没有影响，但顺序关系仍成立。 -/
example : List.Sublist [1, 1] [1, 1, 1] := by decide

/-- 连续同值：重复样点不掩盖真实删除——长度仍然变短。
回放只需一份证据（`decide`），不必列举重复样点可能占据的所有位置。 -/
example : [1, 1].length < [1, 1, 1].length :=
  length_lt_of_sublist_of_ne (by decide) (by decide)

/-! ## 等长错序：两个不同值被调换 ⇒ 拒绝 -/

/-- `[2, 1]` 与 `[1, 2]` 长度相等、统计值相同，但次序不同，顺序关系不成立。 -/
theorem not_sublist_swap : ¬ List.Sublist [2, 1] [1, 2] := by decide

/-- 同一拒绝也可由通用结论独立推出：
若关系成立，等长将迫使两份记录完全相同，与 `[2, 1] ≠ [1, 2]` 矛盾。 -/
example : ¬ List.Sublist [2, 1] [1, 2] := fun h =>
  absurd (eq_of_sublist_of_length_eq h rfl) (by decide)

end Course.Subsequence
