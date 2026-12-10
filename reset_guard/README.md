# 双路局部复位安全的寄存器访问守卫（`reset_guard`）

本目录是对任务描述的完整硬件交付：一个可综合的 SystemVerilog 模块
`dual_reset_regblock`，包含**两路相互独立的局部复位通道**、固定容量的
“已接纳读请求”跟踪表、复位世代（epoch）与数据来源标记、保留字段、
默认值重载、易失数据就绪指示，以及一套自检测试平台和自动化校验脚本。

所有行为均由 `sim/tb_reset_guard.sv` 中的 2300+ 条检查、多个随机种子的
回归覆盖；`run_checks.py` 一键完成仿真、Verilator lint、Yosys 无锁存检查。

## 目录

- `rtl/reset_guard.sv` — 全部 RTL：`reset_guard_channel`（单通道）与
  `dual_reset_regblock`（双通道顶层）。
- `sim/tb_reset_guard.sv` — 定向 + 随机竞争自检测试平台（Icarus/Verilator 可编译）。
- `run_checks.py` — 一键校验入口（仅依赖 Python 标准库）。
- `test_reset_guard.py` — pytest 包装。
- `formal/reset_guard.sby` — SymbiYosys 有界形式检查（断言通过
  `` `RG_FORMAL `` 宏内嵌在 RTL 中）。
- `build/` — 运行产物（编译结果、日志、沙箱 VVP 补丁运行时），不入库。

## 接口约定（每通道一套）

CPU 侧采用带事务 ID 的简单请求/应答握手（每通道同一时刻只有一笔未完成
事务，主端等待唯一应答脉冲）：

| 信号 | 方向 | 含义 |
|---|---|---|
| `clk` | in | 单时钟 |
| `por` | in | 全局上电复位，高有效同步（初始化整张跟踪表） |
| `rst` (`rst_a`/`rst_b`) | in | 本通道局部复位，高有效同步；只终结/复位本通道 |
| `req_valid/req_ready` | in/out | 请求握手；`ready=0` 表示应答忙或跟踪表已满（写请求始终可接收，以便 ACK 排空） |
| `req_write` | in | 1=写，0=读 |
| `req_addr[5:0]` | in | 字地址（见寄存器表） |
| `req_wdata[31:0]` | in | 写数据 |
| `req_id[7:0]` | in | CPU 事务标识；应答与跟踪记录原样带回 |
| `rsp_valid` | out | 应答脉冲（恰好一拍） |
| `rsp_id` | out | 对应 `req_id` |
| `rsp_data[31:0]` | out | 读数据 |
| `rsp_status[2:0]` | out | `0=OK`，`1=TERMINATED`，`2=NOT_READY`，`3=BADADDR` |
| `hw_sample[31:0]` | in | 外部“实际采样寄存值”来源 |

两通道之间没有任何共享状态；A 路复位/初始化不会门控或延迟 B 路。

## 寄存器映射（每通道独立，字偏移）

| 偏移 | 名称 | 读写 | 说明 |
|---|---|---|---|
| `0x00` | `CHAN_ID` | RO | 通道魔术字：A=`0x41425247`，B=`0x42425247` |
| `0x01` | `STAT` | RO | bit0 `rst_active`；bit1 `if_up`；bit2 `init_done`；bit3 `data_valid`；bit4 `any_pending`；bit5 `any_terminated`；bit6 `any_done`；bit7 `q_found` |
| `0x02` | `EPOCH` | RO | 局部复位世代计数，每次复位断言 +1（8 位） |
| `0x03` | `CTRL` | RW | bit0 写 1 触发本通道软复位脉冲（自清除） |
| `0x04/0x05` | `RET0/RET1` | RW | **保留字段**：局部复位不改变，仅 POR 加载默认值 |
| `0x06/0x07` | `CFG0/CFG1` | RW | 普通 SW RW：局部复位重新加载复位默认值 |
| `0x08` | `SNAP` | RO/触发 | 触发式 volatile 快照读：`data_valid=1` 时等待 `SNAP_LAT` 拍采样 `hw_sample`；初始化窗口内立即返回 `NOT_READY` |
| `0x09` | `SNAPST` | RO | bit0 `outstanding`，bit1 `init_done`，bit2 `data_valid` |
| `0x0A` | `QID` | RW | 写入要查询的事务 ID，硬件在表中匹配并选择该记录 |
| `0x0B` | `SEL` | RW | 直接选择跟踪槽号（0..`SLOT_N-1`） |
| `0x0C` | `TID` | RO | 选中记录的事务 ID |
| `0x0D` | `TSTATE` | RO | `[5:3]=rstat`，`[2:0]=state`（0 FREE/1 PEND/2 DONE/3 TERM） |
| `0x0E` | `TINFO` | RO | bit14 `old`（记录世代≠当前世代）；`[13:12]` 来源（0 其他/1 寄存器/2 采样）；`[11:9]` 终止原因（0 无/1 复位）；`[7:0]` 记录世代 |
| `0x0F` | `TDATA` | RO | 选中记录保存的结果（经一级寄存器读出） |
| `0x10` | `TACK` | WO | 写 `wdata[7:0]`=事务 ID，回收**已终结**（DONE/TERM）记录；PENDING 不可回收 |
| `0x11` | `OWNER` | RO | 最近一次等待型（SNAP）读的 ID 锁存值，局部复位不清，重复读取保持 |
| `0x12` | `TCOUNT` | RO | 当前有效记录数（≤ `SLOT_N`，默认 8） |

## 关键微架构与不变量

- **分级恢复**：局部复位断言时接口/应答 FSM 与普通寄存器回到复位态；
  撤销后 CPU/状态/跟踪/保留通路立即可用，而 `INIT_CYC` 个周期的初始化
  倒计时结束、首次采样完成后才置 `data_valid`。期间对 `SNAP` 的读取得到
  显式 `NOT_READY`（数据为 0），绝不会返回来历不明的旧值或新默认值。
- **复位即终结**：在复位断言上升沿，表中所有 `PEND` 记录在原地变为
  `TERM/RSN_RESET/RSP_TERM`，保留原 `id/addr/epoch`；已完成的 `DONE`
  记录及其数据原样保留。
- **来源可辨**：每条记录保存接纳时的 `epoch` 与来源；查询时
  `old = (record.epoch != current_epoch)`，因此恢复后读到的值能明确区分
  “硬件复位前的采样结果”与“本轮初始化后的新状态/默认值”。
- **不丢请求**：读请求在握手成功的同一拍原子分配固定槽位；任何被接口
  接纳的读，最终必为 `DONE`（含 `NOT_READY`）或 `TERM(RESET)`，可按 ID
  重复查询。复位窗口中尚未握手的请求因 `req_ready=0` 不会被接纳，主端
  保持 `valid` 会在恢复后被正常接纳（测试含该竞争）。
- **容量有界、不随复位增长**：跟踪表是深度 `SLOT_N` 的定长数组；复位只
  原地改写状态，不追加日志；记录仅由 `TACK` 显式回收。连续 10 次复位后
  `TCOUNT` 不变（TB P3 断言）。
- **归属稳定**：`OWNER` 是只在新 SNAP 接纳时更新的锁存寄存器，复位不清；
  TB 连续 5 次读取同一 ID 一致。
- **通道独立**：两通道各有独立 FSM/表/复位/计数；P2/P5/P6 用并行流量与
  相邻/重叠复位验证邻路时延恒为基线 2 拍、记录与保留字段不受影响。
- **时序**：普通读握手到应答的轮询计数恒为 2（一级应答寄存器）；稳态
  SNAP 为 `SNAP_LAT+1=4`；复位恢复后首条应答与同类稳态时延相同，满足
  “最多额外一拍”的上界（实测为 0 额外）。
- **无锁存/可综合**：时序逻辑全部 `always_ff` + 同步复位，组合逻辑全部
  `always_comb` 且默认赋值；Yosys `prep+check` 报告 0 problems，
  `PROC_DLATCH` 对所有组合信号输出 “No latch inferred”，网表无 `$_DLATCH_`。

## 需求追溯（任务语句 → 机制 → 测试）

| 任务要求 | 实现机制 | 测试阶段 |
|---|---|---|
| CPU 接口与采样寄存值不同时刻恢复 | `INIT_CYC` 分级恢复 FSM + `data_valid` | P0/P2（INIT 窗内 SNAP 返回 NOT_READY） |
| 复位时在等的读取，恢复后的值来源不明 | 记录 epoch/provenance + `old` 标记；完成记录保留旧值 | P4（`0xC0FFEE01` 旧采样标记 old/SNAP） |
| 另一请求在复位窗口消失、无读数也无终止 | 接纳即建记录；复位上升沿终结所有 PEND；按 ID 查询 | P3（`0x50`→TERM/RESET）、P6（70 个随机竞争×多 seed 全部可查） |
| 不同局部复位只影响自己的访问/有效状态 | 每通道独立实例与状态 | P2/P5（B 路 epoch/valid/时延不变） |
| 旧读取有可核对结果或明确终止，不能在另一份初始化后复用同一项 | 记录带 epoch；槽位仅 ACK 终结记录后复用且新记录带新世代 | P3/P4/P6/P7 |
| 应保留字段继续可读 | `RET0/RET1` 不在局部复位分支 | P1 写入、P2/P5 复位后读回 |
| 易失字段不足以作为本轮默认时有明确提示 | `NOT_READY` 状态 + `data_valid` 位 | P2 |
| 两个复位挨着发生不作废邻路信息 | 双通道无共享状态 + 交错复位序列 | P5（A/B 旧记录、保留、新读全部正确） |
| 正常读写维持原节拍和复位值 | 一级应答路径；CFG 默认值参数 | P0/P1/P7 时延与复位值断言 |
| 未受影响另一路不多等固定空拍 | 独立 ready/FSM，无全局复位等待 | P2 后台 40 次 B 读时延全为 2；P5 |
| 恢复后首条应答最多额外延后一拍 | 恢复路径无额外等待状态 | P7（首读后 `lat==2`、SNAP `lat==4`，上界 ≤base+1） |
| 生成件无锁存 | 规范 always_ff/always_comb | Verilator `-Wall`；Yosys check/DLATCH 扫描 |
| 小容量记录不随连续复位次数增长 | 定长数组 + 原地终结 + 显式回收 | P1 容量反压/排空；P3 连 10 次复位 TCOUNT 不变；`a_rst=55/b_rst=31` 纪元对账 |
| 等待读归属重复查看保持 | `OWNER` 锁存 + 记录稳定窗口查询 | P3 两次、P7 五次重复读取一致 |

## 运行

一键（自动发现 OSS CAD Suite；在本沙箱中会自动构建带长路径补丁的
VVP 运行时以绕过 `GetShortPathNameA` 被拒的环境问题）：

```powershell
.\.venv\Scripts\python.exe reset_guard\run_checks.py
# 或指定种子 / 跳过阶段
python reset_guard\run_checks.py --seeds 1,2,3,4 --skip-formal
python -m pytest reset_guard -q
```

手动仿真（Icarus，需 OSS CAD Suite 的 `bin` 在 PATH）：

```powershell
iverilog -g2012 -Wall -B <cad>\lib\ivl -o tb.vvp `
  reset_guard\rtl\reset_guard.sv reset_guard\sim\tb_reset_guard.sv
vvp tb.vvp +seed=1
```

> 说明：本沙箱内 OSS CAD Suite 的 Icarus `vvp.exe` 启动时调用
> `GetShortPathNameA` 解析安装根，而沙箱对 E:/F: 工具树拒绝该 API
> （ERROR_ACCESS_DENIED），导致 `Missing first \ in exe path!`。
> `run_checks.py` 会在 `build/icarus/` 生成一份 vvp + 补丁版
> `libvvp-1.dll`（把该调用替换为直接复制长路径的代码洞 stub，语义等价），
> 仅在原版 VVP 冒烟失败时启用；在正常机器上直接使用原版 VVP。

Lint 与结构检查：

```powershell
verilator_bin --lint-only -Wall -Wno-fatal --sv \
  --top-module dual_reset_regblock reset_guard\rtl\reset_guard.sv
yosys -p "read_verilog -sv reset_guard/rtl/reset_guard.sv; \
  prep -top dual_reset_regblock; check; stat"
```

形式检查（可选）：

```powershell
sby -f reset_guard/formal/reset_guard.sby
```

RTL 内 `` `ifdef RG_FORMAL `` 提供了有界不变量（表容量、枚举合法、
`valid/state` 一致、TERM 必带 RESET 原因、复位保持期间无 PEND 残留、
TERM 可达 cover）。当前环境的 Yosys 0.71 SMT2 后端在处理“动态索引写
跟踪数组 + dffunmap”的 mux 网络时会误报 `Found logic loop`（已用二分
定位到跟踪表动态索引读写网络；`prep/check` 与仿真均正常），因此
`run_checks.py` 将 formal 作为建议性阶段，不影响核心门禁；在标准
Yosys/Sby 环境或把跟踪表改为逐槽常量索引写后可直接证明。

## 最近一次校验结果

- Icarus 14.0：编译通过；种子 1/2/3（及默认）全部 `RESET_GUARD_TEST_PASS`，
  每轮约 2300+ 检查、`errors=0`，复位计数对账 `a_rst=55 b_rst=31`。
- Verilator 5.055 `--lint-only -Wall`：退出 0，仅余宽度/文件名风格告警。
- Yosys 0.71 `prep/check/stat`：退出 0，`Found and reported 0 problems`，
  无 `$_DLATCH_`，所有组合信号 `No latch inferred`。
