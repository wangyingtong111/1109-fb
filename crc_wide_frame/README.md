# 宽字 CRC 帧尾与帧边界结果模块

本目录交付一个可综合的参数化宽字 CRC 流模块、独立 Python 参考模型、
Icarus/Verilog 测试台、VCD 波形比对器和 Yosys 综合检查。设计重点是：

- 一个 32 位宽字每拍处理最多 4 个字节，连续输入时维持每拍一个字；
- 最后一个字用显式 `s_tail_bytes` 表示有效低字节数，支持 1..4 字节尾；
- 保留普通整字输入：尾字 `s_tail_bytes=4`，或旧约定下 `s_tail_bytes=0 + s_last=1`
  也按完整宽字处理；
- 空帧由 `s_valid=s_start=s_empty=1` 显式提交，不需要任何数据字节；
- 每个完成事务输出 `m_result_seq/m_result_id/m_crc/m_result_empty`，并可停等保持；
- CRC 状态寄存器只有一份；尾长只选择组合字节迭代的有效 lane，不按尾长复制状态寄存器；
- 同一套场景分别用反射 CRC-16/ARC 和不反射 CRC-16/IBM-3740 对照。

## 快速运行

在工作区根目录执行：

```powershell
.\.venv\Scripts\python.exe crc_wide_frame\scripts\run_validation.py
```

也可以使用 PowerShell 入口：

```powershell
crc_wide_frame\scripts\run_validation.ps1
```

只跑 Python 回归：

```powershell
.\.venv\Scripts\python.exe -m pytest crc_wide_frame\tests -q -p no:cacheprovider
```

打开波形：

```powershell
gtkwave crc_wide_frame\build\waves\crc16_arc.vcd
gtkwave crc_wide_frame\build\waves\crc16_ccitt_false.vcd
```

脚本当前会重新生成命令表、编译两套配置、运行仿真、解析 VCD、写 CSV/Markdown/JSON，
并对两套 CRC 参数分别运行 Yosys 综合和锁存单元扫描。最近一次完整运行结果为
`42/42 checks passed`。

## 文件结构

- `rtl/crc_wide_frame.v`：可综合 Verilog-2001 RTL。
- `tb/tb_crc_wide_frame.v`：读入 `scenario.hex` 的数据驱动测试台，转储 `wave.vcd`。
- `ref/crc_reference.py`：独立位级与表驱动 CRC 参考、标准参数和命令打包。
- `ref/scenario.py`：9 个帧的确定性场景、256 周期命令表和周期级 golden 模型。
- `ref/vcd_reader.py`：无第三方依赖的 VCD 解析器。
- `scripts/run_validation.py`：编译、仿真、波形比对、报告和综合总控。
- `scripts/run_validation.ps1`：Windows PowerShell 入口。
- `tests/test_crc_wide_frame.py`：参考向量与场景覆盖 pytest。
- `build/VALIDATION_REPORT.md`：总报告。
- `build/reports/waveform_review_<config>.md`：单配置波形复查报告。
- `build/reports/timeline_<config>.csv`：每个时钟沿的信号时间线。
- `build/waves/<config>.vcd/.fst`：生成的波形。
- `build/synth/`：两套参数的 Yosys 网表、日志和摘要。

## 接口与时序约定

字节 lane 顺序为小端 lane 打包：`s_data[7:0]` 是帧内第 0 个传输字节，
`s_data[15:8]` 是第 1 个字节，依此类推。

输入命令拍：

| 信号 | 含义 |
|---|---|
| `clk` / `reset` | 单时钟域；`reset` 为同步高有效复位。 |
| `s_valid` | 当前命令/宽字拍有效。 |
| `s_ready` | DUT 可接收当前拍；结果槽被占且 `m_result_ready=0` 时拉低。 |
| `s_start` | 帧首拍；非空帧与第一个数据字同拍，空帧与 `s_empty` 同拍。 |
| `s_last` | 当前数据字是最后一个宽字。 |
| `s_empty` | 显式零字节帧提交拍。 |
| `s_frame_id[7:0]` | 发送端给出的事务编号，结果原样回传。 |
| `s_tail_bytes[2:0]` | 末字有效低字节数；`1..4` 为新尾约定，`4` 即整字。 |
| `s_data[31:0]` | 宽字数据；未使用的高 lane 被忽略。 |

输出结果通道：

| 信号 | 含义 |
|---|---|
| `crc_state[15:0]` | 未做输出反射/异或的内部 CRC 寄存器，便于波形复查。 |
| `m_crc[15:0]` | 按参数完成输入/输出反射和 `xor_output` 后的最终校验。 |
| `m_result_valid` | 当前结果槽中有有效帧结果。 |
| `m_result_seq[7:0]` | 每个完成事务递增的唯一序号，即使 ID 复用也可区分。 |
| `m_result_id` | 与输入 `s_frame_id` 对应的帧 ID。 |
| `m_result_empty` | 该结果是否来自空帧。 |
| `m_result_held` | `m_result_valid && !m_result_ready`，表示结果正在停等保持。 |
| `m_result_ready` | 接收端确认/取走结果；握手后清除 `m_result_valid`。 |

完成最后一个数据字或空帧提交的同一个上升沿，RTL 更新 `crc_reg` 并装载结果寄存器；
因此在 VCD 周期快照中，输入边界信号和新的 `m_result_seq/m_crc` 属于同一帧边界。
停等期间结果值保持不变；接收端给出 `m_result_ready=1` 后才允许下一帧开始。
下一帧 `s_start` 始终以 `INIT` 作为 CRC 源，不继承上一帧尾字处理后的状态。

## 对照的现有 CRC 参数

| 配置 | 来源参数 | Width | Poly | Init | RefIn | RefOut | XorOut | `"123456789"` 检查值 |
|---|---|---:|---:|---:|:---:|:---:|---:|---:|
| `crc16_arc` | `CRC16_ARC` / CRC-16/ARC | 16 | `0x8005` | `0x0000` | 1 | 1 | `0x0000` | `0xBB3D` |
| `crc16_ccitt_false` | `CRC16_IBM_3740` / CRC-16/CCITT-FALSE | 16 | `0x1021` | `0xFFFF` | 0 | 0 | `0x0000` | `0x29B1` |

Python 位级实现、表驱动实现和仓库内 Amaranth CRC catalogue 对 9 个场景帧全部一致。

## 场景与波形复查点

两套 CRC 使用完全相同的 256 周期命令表和帧序列。关键周期以 ARC 波形的 VCD
周期索引为准（CCITT 周期相同，CRC 值不同）：

| 结果 | 周期/时间 | ID | 内容 | ARC CRC | CCITT CRC | 边界/停等特征 |
|---:|---:|---:|---|---:|---:|---|
| F1 | 2 / 55 ns | 1 | 10 字节：4+4+2 尾 | `4204` | `C241` | 末字 `tail=2`；保持到周期 7 应答 |
| F2 | 9 / 125 ns | 2 | 仅 1 字节 `A5` | `7BC0` | `04BF` | 末字 `tail=1`；保持到周期 13 |
| F3 | 15 / 185 ns | 3 | 正好 4 字节整字 | `FA10` | `54F0` | 单个完整 32 位字 |
| F4 | 19 / 225 ns | 4 | 8 字节两个整字 | `8FD9` | `DB77` | 长帧连续两拍；保持到周期 24 |
| F5 | 26 / 295 ns | 5 | 空帧 | `0000` | `FFFF` | 跟在 F4 后；`s_empty=1`；保持到周期 30 |
| F6 | 33 / 365 ns | 6 | 6 字节长帧 + 2 字节尾 | `6D0B` | `9671` | 与 F7 相邻，间隔 1 周期 |
| F7 | 34 / 375 ns | 7 | 1 字节 | `5140` | `08DF` | F6 结束后下一拍开始 |
| F8 | 37 / 405 ns | 8 | 7 字节：4+3 尾 | `C5BE` | `180A` | 与 F9 相邻 |
| F9 | 38 / 415 ns | 9 | 空帧 | `0000` | `FFFF` | F8 后下一拍无有效字节提交空事务 |

`build/reports/timeline_crc16_arc.csv` 和
`build/reports/timeline_crc16_ccitt_false.csv` 保存了每个上升沿的输入命令、
内部 `crc_state`、结果寄存器和保持/应答信号，可逐行核对上述关系。

## 验证与综合结论

- Icarus Verilog 编译两套宏配置均无错误，测试台打印 `TB_PASS result_seq=9`。
- Python VCD 解析器对前 256 个命令上升沿、17 个关键信号逐周期比较：
  两套配置均为 `0 mismatches`。
- 9 个结果的序号、ID、CRC、空帧标志和完成周期与 Python golden 事件完全一致。
- 停等检查确认 F1/F2/F4/F5 在应答前 CRC、ID、seq 稳定且 `m_result_held=1`。
- 相邻检查确认 F6→F7、F8→F9 均为 1 周期 / 10 ns 间隔，结果序号和 ID 在边界拍切换。
- Yosys 0.71 对 ARC 与 CCITT 参数分别 `synth`、`check`、`stat`：
  `check` 均报告 `0 problems`；未发现 `$_DLATCH` 单元或 latch warning，
  日志包含 `No latch inferred`；寄存器统计总数为 59 个触发器位。
- Verilator 5.055 `--lint-only -Wall` 对 RTL 通过。Windows 包装器需要设置
  `VERILATOR_ROOT` 为 OSS CAD Suite 的 `share/verilator` 目录。

## 复用为其他宽度/参数

RTL 参数包括 `DATA_WIDTH`、`CRC_WIDTH`、`POLY`、`INIT`、`REFLECT_IN`、
`REFLECT_OUT`、`XOR_OUT`、`FRAME_ID_WIDTH` 和 `TAIL_COUNT_WIDTH`。
当前测试和场景固定 `DATA_WIDTH=32`、CRC 宽度 16；修改宽度时需同步调整
测试台 localparam、命令打包字段和 `TAIL_COUNT_WIDTH`（至少能表示 `DATA_BYTES`）。
CRC 位步进函数要求 `CRC_WIDTH >= 8`。
