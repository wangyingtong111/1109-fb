# 宽事件计数的原子快照读口

本交付在 Amaranth 中实现参数化事件计数器，并通过独立快照寄存器向窄地址读口提供
同一确认时刻的完整计数值。活动计数、清除轮次和快照读取互不阻塞。

## 交付文件

- `amaranth/lib/event_counter.py`：核心实现 `SnapshotEventCounter`，并提供
  `EventCounter`、`SnapshotCounter` 别名。
- `amaranth/lib/counter.py`：常规 `amaranth.lib.counter` 入口，重新导出同一实现。
- `tests/test_lib_event_counter.py`：接口、波形场景、随机周期流和极端宽度测试。
- `tests/event_counter_verification.py`：独立 Python 参考模型、Amaranth 仿真、
  Icarus Verilog 回放和 Yosys 综合检查。

## 时序与一致性规则

- `clk` 为上升沿时钟，`rst` 为高有效同步复位，复位优先级高于计数、清除和快照。
- `event_i` 每拍最多接受一个事件；连续事件时计数每拍加一，快照和读操作不增加等待周期。
- `clear` 将活动计数清零并将 `round` 加一。若同一拍 `event_i=1`，采用“清除后的新一轮
  接收该事件”的可观察规则：该拍结束后 `count=1`、`round` 加一，且
  `clear_event = clear & event_i` 可直接观察碰撞。
- `snapshot_req` 的上升沿被识别为一次快照确认。该拍的计数/轮次更新结果在同一时钟沿
  原子写入 `snapshot_count` 和 `snapshot_round`，`snapshot_ack` 给出一拍确认脉冲，
  `snapshot_valid` 保持到下一次快照或复位。
- `read_addr=0` 选择最低段，地址递增依次向高位选择；末段不足 `read_width` 时高位补零。
  `read_data` 只从保持不变的快照寄存器经地址译码输出，因此先高后低或先低后高都重建
  同一个快照值；同一快照内重复查询同一地址得到相同数据。
- 真实读接受条件为 `read_en & snapshot_valid`，此时 `read_ack=1`。软件核查只应使用
  被接受的读记录重建：
  `value |= read_data << (read_addr * read_width)`。

## 已执行验证

运行：

```powershell
.\.venv\Scripts\python.exe -m pytest -o addopts= -p no:cacheprovider -q tests/test_lib_event_counter.py
.\.venv\Scripts\python.exe tests/event_counter_verification.py --output event_counter_snapshot/build
.\.venv\Scripts\python.exe -m pytest -o addopts= -p no:cacheprovider -q tests/test_lib_fifo.py tests/test_lib_cdc.py tests/test_lib_memory.py
```

当前工作区的结果：

- 新增事件计数器测试：`6 passed, 9 subtests passed`，覆盖接口、两组波形、随机流、
  奇数/极端宽度矩阵和单拍吞吐。
- 指定基线回归：`58 passed`。
- 端到端脚本完成两组配置、各五个波形场景，并完成 Amaranth、Icarus Verilog 和 Yosys 对拍。

| 配置 | 位宽/读宽/轮次宽 | 波形与接受读 | 低半字进位 | Yosys 触发器位 | 锁存器 |
| --- | ---: | --- | ---: | ---: | --- |
| `narrow_8x4` | `8/4/2` | 高先读、低先读各 122 周期、14 次接受读；三个专项场景通过 | 6 | 23 | 0 |
| `wide_16x8` | `16/8/4` | 高先读、低先读各 1082 周期、14 次接受读；三个专项场景通过 | 4 | 43 | 0 |

波形覆盖了跨多个周期拆分高低半字、重复查询、读间停顿、至少两次低位进位、清除与事件
同拍重叠、清除/事件/快照被复位打断、读完后立即请求新快照。带 `--output
event_counter_snapshot/build` 运行时，证据和 VCD/trace 写入本目录的 `build/`，其中包括
`VERIFICATION_REPORT.txt`、`summary.json`、两套生成 Verilog、Icarus 回放 trace 和 Yosys 日志。
不带 `--output` 时脚本默认写入仓库根目录的 `build/event_counter/`；该根 `build/` 按仓库
`.gitignore` 规则不进入 Git 产物，但同一脚本可随时重新生成全部证据。

## 资源开销

相对原始计数器，快照路径只增加一份完整计数宽度寄存器、一个常量宽度的轮次标签和少量
有效/边沿/确认控制位；窄读口是组合地址译码，不按段数复制计数状态。两组配置的实测
寄存器位数分别为 `2*8 + 2*2 + 3 = 23` 和 `2*16 + 2*4 + 3 = 43`，Yosys
`check` 与 `select -assert-none t:$_DLATCH_*` 均通过，未发现意外锁存器或存储器。
