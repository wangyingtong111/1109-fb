# RV32 本地异常测量与静态/运行对应报告

本目录提供一个完全自包含的裸机测量工程，用来回答一个静态分析无法回答的问题：
**一个 ELF 里存在两个“有意触发本地异常”的测试分支，某一轮运行中究竟哪一个真的进入了
异常记录、发生在什么地址、返回到哪里、当时的状态是什么。**

环境里没有可用的 RISC-V 交叉编译器（LLVM 可执行文件被主机策略拦截），但 QEMU
11.1（`qemu-system-riscv32`）与 Python + 仓库内 `pyelftools` 可用。因此本工程用纯
Python 实现了一个最小 RV32IM 汇编器和 ELF32 生成器，固件在 QEMU `virt` 机器上触发
真实的机器态异常，再由报告器把静态入口与运行事件一一对应。

## 目录结构

```
measure/
  firmware/firmware.s      # 裸机固件：两个异常测试分支 + 共享陷阱处理 + 共享末尾
  tools/
    rv32asm.py             # 最小 RV32IM 两遍汇编器
    elfbuild.py            # ELF32 小端镜像生成器（节头/程序头/符号表）
    build_firmware.py      # 为每种运行配置生成独立 ELF/bin/地址映射
    run_variants.py        # 在 QEMU 上运行全部变体并捕获 UART 转录
    report.py              # pyelftools 静态视图 + 运行事件对应报告
    measure_overhead.py    # 校验 2x 时间与 1 MiB 记录量约束
    disasm_check.py        # 辅助：反汇编已构建 ELF（排查用）
    build_probe.py         # 辅助：puthex 独立自测
  tests/test_measure.py    # pytest：汇编、ELF、解析、对应、计数、预算
  build/ runs/ reports/    # 产物目录
  run_all.py               # 一键 构建 -> 运行 -> 报告 -> 预算校验
```

## 固件设计

两个静态入口都包含一条故意的非法指令（编码为全 0 的字），执行时 CPU 抛出
`mcause = 2`（illegal instruction）的本地陷阱，跳入共享的机器态处理程序：

- `test_exc_1`：`exc1_illegal`（故障地址）-> 异常 -> `exc1_resume`（返回地址）
- `test_exc_2`：`exc2_illegal`（故障地址）-> 异常 -> `exc2_resume`（返回地址）

陷阱处理程序把 `mepc` 加 4 后 `mret`，于是控制流回到该分支的 resume 标签，普通流程
（包括所有模式都会执行的共享末尾 `shared_tail`）照常跑完，最后写 SiFive 测试寄存器
干净关机。

内存布局（QEMU `virt`，RV32）：

| 区域 | 地址 | 说明 |
| --- | --- | --- |
| `.text` | `0x80000000` 起 | 代码，ELF 入口 `_start` |
| `.data` 陷阱帧 | `0x80001000–0x8000103f` | MODE_MAGIC、寄存器保存区 |
| `.data` 事件日志 | `0x80001040` 起 | 内存中的结构化事件记录 |
| 任务栈 | 栈顶 `0x80020000` | 普通流程使用 |
| 陷阱栈 | 栈顶 `0x80030000` | 陷阱处理专用，与任务栈隔离 |
| `.rodata` | `0x80004000` 起 | UART 字符串 |
| UART 16550 | `0x10000000` | 普通输出与诊断记录 |
| SiFive finisher | `0x00100000` | 写 `0x5555` 干净退出 |

陷阱处理使用独立陷阱栈和被调用者保存寄存器（`s3–s6`、`s9`）持有字段，因此 UART
助手函数的压栈绝不会破坏被中断任务的栈帧或事件字段。

## 运行配置（每个配置是独立 ELF）

模式字位于 `MODE_MAGIC`，低字节选择分支，`0x100` 位启用诊断记录：

| 变体 | 模式字 | 进入的分支 | 是否输出诊断记录 |
| --- | --- | --- | --- |
| `none` | `0x000` | 无 | 否 |
| `entry1` | `0x001` | 仅入口 1 | 否（静默处理并返回） |
| `entry1_diag` | `0x101` | 仅入口 1 | 是 |
| `entry2` | `0x002` | 仅入口 2 | 否 |
| `entry2_diag` | `0x102` | 仅入口 2 | 是 |
| `both_diag` | `0x103` | 入口 1 紧接入口 2 | 是（两条） |

## 需求对应

- **两个静态入口都在文件里，但要知道本轮谁真的进入**：报告器基于 `pyelftools`
  读取 `test_exc_1/2`、`excN_illegal`、`excN_resume` 的符号与地址范围（静态事实），
  再与运行时 `EXC` 记录的 `EPID/EPC/RET` 比对，地址完全一致时标记
  `address_correlation=exact`。
- **实际异常、地址、返回普通流程的状态相互对应**：每条记录含 `EPID`（入口身份）、
  `EPC`（故障地址）、`RET`（mepc+4 后的返回地址）、`CAUSE`、`MTVAL`、`DIAG`。
- **两个静态入口同时存在而本轮一个都没进时，空结果要有运行证据**：`none` 等变体
  报告 `record_count=0`，同时给出 `QEMU clean exit=True` 与 `normal_tail_observed=True`
  作为“确实运行过、共享末尾执行过、只是没有事件”的证据，入口状态标 `not-observed`。
- **先后进入两个相邻入口时，即便末尾输出相同也保持各自次数和位置**：`both_diag`
  产生两条独立记录，`EPID=1` 与 `EPID=2` 各自计数、各自定位，互不合并。
- **非异常的正常末尾采样不增加记录**：`shared_tail` 只打印 `TAIL sample ok`，
  任何变体里它都不会产生 `EXC` 行（测试显式校验记录数）。
- **观察缺失时标未确认，不拿未走路径冒充实际**：无法与静态入口对应的事件进入
  `unmatched_events`，地址对不上时字段为 `UNCONFIRMED`，报告从不把静态存在但未观察
  到的路径说成已发生。
- **原符号报告与静态入口范围继续可用**：未改动 `pyelftools`；仓库自带
  `scripts/readelf.py -s` 可直接读取这些 ELF 的完整符号表。
- **时间不超过普通运行 2 倍、每轮记录不超过 1 MiB**：`measure_overhead.py` 实测
  诊断/普通时间比约 `1.03x`，双事件记录仅约 180 字节。

## 用法

```
python measure/run_all.py
```

或分步执行：

```
python measure/tools/build_firmware.py
python measure/tools/run_variants.py
python measure/tools/report.py
python measure/tools/measure_overhead.py
python -m pytest measure/tests -q
```

每个变体在 `measure/reports/` 下生成 `.txt`（人读）与 `.json`（机读）两份报告。
