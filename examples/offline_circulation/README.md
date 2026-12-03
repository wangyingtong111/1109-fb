# 离线传阅服务：按实际接件身份生成回复草稿（本地示例）

本目录用完全本地的示例邮件验证 `Mail::Message#reply` 新增的“选择接件身份”约定。
脚本只读取 `fixtures/` 下的本地邮件与信封证据，把回复写成草稿文件，
**不调用任何投递方法、不发送邮件、不修改原始邮件**。

## 业务场景

收到的通知 `fixtures/notification-archive.eml` 的 `To` 依次是：

1. `intake@example.test`（受理入口，列表第一项）
2. `archive@example.test`（档案队列，本次实际打开并受理的队列）

原邮件的 `Reply-To: Handler <handler@example.test>`、`Message-ID: <parent@local.test>`
以及引用链必须保持不变；回复草稿的发件身份必须体现“档案队列处理”，即 `From: archive@example.test`，
而不是沿用 `To` 第一项 `intake@example.test`。

## 新增约定

```ruby
draft = notice.reply(
  receiving_identity: 'archive@example.test'          # 应用明确声明的接件别名/地址/显示名短语
)
draft.from                          #=> ['archive@example.test']
draft.to                            #=> ['handler@example.test']  （仍沿 Reply-To / From）
draft.in_reply_to                   #=> 'parent@local.test'
draft.receiving_identity_status     #=> :selected
draft.draft_sendable?               #=> true
draft.receiving_identity_resolution.explanation
```

- 不传约定、或只有一条 `To` 时，行为与旧版完全一致：`From` 取 `To` 第一个格式化地址，
  现有调用方无需重建任何头。
- `receiving_identity` 可以是地址、本地别名，或完整短语（如 `档案队列 <archive@example.test>`）；
  同一地址以不同显示名出现时，用短语或 `receiving_display_name:` 遵循应用的选择说明。
- 实际候选来自 `mail[:to].receiving_candidates`，按 `To` 头顺序保留地址优先级。
- 声明的别名在实际候选中不存在时，状态为 `:needs_review`、`draft_sendable? == false`，
  不会悄悄回退到第一项 `intake`；草稿带 `X-Receiving-Identity-Status: needs_review`
  与原因头，解析对象给出中文说明和候选列表。
- 信封证据（源消息上的 `mail.smtp_envelope_to`，或调用参数 `envelope_to:`）与应用声明
  同时可读时，按实际信封核对：一致 → `:selected`（`envelope_verified`）；
  没有信封证据 → 按应用候选继续（`application_declared`）；
  两者矛盾 → `:needs_review`（`envelope_identity_conflict`），不生成可发送草稿。

## 运行

在仓库根目录执行（无需网络、无需额外 gem）：

```powershell
F:\Tools\Ruby40-x64\bin\ruby.exe examples/offline_circulation/build_drafts.rb
# 或： ruby -Ilib examples/offline_circulation/build_drafts.rb
```

脚本会断言全部关键结果，全部通过时退出码为 0，并打印
`ALL_OFFLINE_DRAFT_CHECKS_PASSED` 与一行 `GSB_MAIL_09_CASE=...`
（其中 `edge` 的目标形状为 `["needs_review", ["intake@example.test", "archive@example.test"]]`）。

## 用例与产物

| 用例 | 场景 | 结果 | 草稿位置 |
| --- | --- | --- | --- |
| `00` | 只有一条 To（archive），默认路径 | `default`，可发送 | `drafts/ready/00-single-to-default.eml` |
| `01` | 两条 To；应用声明 archive；信封一致为 archive | `selected/envelope_verified` | `drafts/ready/01-archive-envelope-verified.eml` |
| `02` | 两条 To；无信封证据；按应用候选 archive | `selected/application_declared` | `drafts/ready/02-archive-no-envelope.eml` |
| `03` | 同一 archive 地址两个显示名；应用短语选“档案队列” | `selected`，保存重载后显示名不变 | `drafts/ready/03-display-name-disambiguation.eml` |
| `04` | 声明 `records@example.test` 不在候选中 | `needs_review`，不可发送，不代选 intake | `drafts/review/04-declared-alias-missing.eml` |
| `05` | 应用声明 archive，信封实际收件人为 intake（证据矛盾） | `needs_review/envelope_identity_conflict` | `drafts/review/05-envelope-conflict.eml` |
| `06` | 对 `01` 已保存草稿局部改标题后另存 | `From` 仍是 archive，线程头保留 | `drafts/ready/06-subject-edit-persisted.eml` |

每个草稿旁边有 `<id>.meta.json`，记录解析结果、线程头与中文说明；
`reports/verification-report.json` 汇总全部断言、探测形状与夹具哈希
（运行前后 `fixtures/`  SHA-256 不变，证明只读原邮件）。

## 说明

- `.eml` 草稿以二进制写入（`File.binwrite`），保留 Mail 生成的 CRLF，避免 Windows
  文本模式把 `\n` 翻倍导致折行头在重读时错位。
- 草稿中自动生成的 `Message-ID` 是 Mail 对新草稿的默认行为，与原邮件的
  `In-Reply-To` / `References` 无关；原 `parent@local.test` 始终作为回复的线程锚点。
- 库行为的 RSpec 覆盖见 `spec/mail/receiving_identity_spec.rb`；既有
  `spec/mail/message_spec.rb` 的全部回复/信封用例保持通过。
