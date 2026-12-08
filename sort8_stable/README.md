# 八路稳定标签排序模块 `sort8_stable`

本目录交付一个可综合 Verilog-2005/SystemVerilog 兼容的八路并行排序模块，以及本地 Icarus Verilog 自检和 Yosys 综合检查。

## 排序语义

- 每拍接收 8 个到达槽 `0..7`，每个槽包含完整 `KEY_WIDTH=8` 位无符号关键字、`TAG_WIDTH=8` 位标签和独立有效位。
- `sort_dir=0` 为升序，`sort_dir=1` 为降序；关键字按完整位宽比较，`0x00` 和 `0xFF` 都可以是真实有效极值。
- 相等关键字始终按原始到达槽号升序排列，与方向无关。
- `in_valid[i]=0` 表示空槽；空槽不使用任何关键字极值编码，并且在两个方向上都排在所有有效项之后。
- 输出按排序后的位置 `0..7` 打包；`out_lane_valid[i]` 标识该输出槽是否有效，`out_count` 给出有效项数。无效输出槽的关键字和标签被清零，但有效性以 `out_lane_valid` 为准。
- 排序网络使用同一份 6 级、24 个比较器的 Bitonic/Odd-Even 风格网络。方向只作为每个比较器的运行时比较选择，不存在升序、降序两套完整网络或两个方向模块。

## 接口与时序

关键字和标签采用打包向量，第 `i` 路字段位于：

- 关键字：`in_key[i*KEY_WIDTH +: KEY_WIDTH]`
- 标签：`in_tag[i*TAG_WIDTH +: TAG_WIDTH]`
- 到达有效：`in_valid[i]`
- 输出字段使用同样的 lane 切片规则，lane 编号是排序后的输出位置。

帧握手采用 `frame_valid/frame_ready`，输出采用 `out_frame_valid/out_ready`：

- `frame_ready = !out_frame_valid || out_ready`。
- `frame_valid && frame_ready` 在时钟沿接受当前整帧，并把组合排序结果写入输出寄存器。
- 当 `out_frame_valid=1` 且 `out_ready=0` 时，输出寄存器保持上一帧；即使下一帧已经出现在输入端口，也不会改变当前结果。
- 暂停解除后，下一拍接受保持中的新帧；从接受沿到新结果寄存器输出为 1 个时钟延迟。连续 `out_ready=1` 时每拍可处理一组，吞吐为 1 帧/拍。

## 题目对照向量

`verify_sort8.py` 内置 22 组确定性帧，并对每组分别生成升序和降序检查，共 44 次定向运行；其中包括：

- `alternating_extrema`：`FF,00,FE,01,FC,02,FA,03` 交替高低，标签 `A0..A7`，覆盖真实 `0x00/0xFF`。
- `two_duplicate_groups`：`0x22` 位于槽 1/6，`0x88` 位于槽 2/7，重复键标签分别保持 `D1,D6` 和 `D2,D7`。
- `sparse_far_duplicate`：有效槽为 `0,3,5,7`；同一 `0x5A` 位于相距最远的槽 0 和 7，升序中标签必须是 `B0` 后 `B7`，降序中仍保持 `B0` 后 `B7`。
- `all_empty`：8 路全无效；输入仍携带任意关键字位，输出 8 个空槽且计数为 0。
- `group_seven`：同一分组键 `0x6B` 和标签 `C0..C6` 占据槽 0..6，两个方向都按槽次输出 `C0..C6`。
- `group_one_survivor`：同一分组只保留槽 6 的 `C6`，输出 lane 0 为 `6B/C6/slot6`，其余为有效空槽。
- 16 组固定种子随机帧，覆盖任意有效掩码和全宽关键字/标签。
- 专用暂停序列：保持 `alternating_extrema` 升序结果 6 个周期，期间切换到 `sparse_far_duplicate` 降序；逐路检查旧结果不变且 `frame_ready=0`。恢复后检查新结果，再连续发送 `two_duplicate_groups`、`group_seven`、`group_one_survivor`、`alternating_extrema(desc)` 四帧；其中 `group_seven -> group_one_survivor` 正是同一分组由七路连续降到一路的相邻对照，四帧按每拍一组完成。

生成的 TB 对每个输出 lane 检查 `valid/key/tag/original_slot/count`。本次完整运行共执行 448 项 lane 检查，其中定向主序列打印 400 行逐路 `actual/expected` 记录；暂停期间的 48 项 lane 保持检查在非详细模式下执行，错误仍会立即报出。

## 复跑方法

Windows PowerShell：

```powershell
cd E:\GSB\lowlevel-formal-20261209\workspaces\74954\sort8_stable
.\run_checks.ps1
```

或直接使用仓库虚拟环境：

```powershell
..\.venv\Scripts\python.exe -B verify_sort8.py
```

脚本只使用 Python 标准库，并自动查找 `iverilog`、`vvp`、`yosys`；若 PATH 中没有，会回退到本批次的 `tools/cad/oss-cad-suite/bin`。

也可以手动执行：

```powershell
iverilog -g2012 -Wall -o build/sort8_sim.vvp rtl/sort8_stable.v tb_sort8_stable.v
vvp build/sort8_sim.vvp
yosys -Q -s synth_check.ys
```

## 综合与结构检查

`synth_check.ys` 执行：

```text
read_verilog -sv rtl/sort8_stable.v
hierarchy -top sort8_stable
select -module sort8_stable
select -assert-count 24 c:u_stage*
select -clear
select -assert-none N:*asc*
select -assert-none N:*desc*
synth -top sort8_stable
check
select -assert-none t:$dlatch
stat
write_json build/synth.json
write_verilog -noattr build/sort8_stable_synth.v
```

`verify_sort8.py` 还会审计 RTL：

- `sort8_compare` 模块定义恰好 1 个；
- `sort8_compare` 实例恰好 24 个，名称覆盖 `u_stage0_pair0..u_stage5_pair3`；
- 24 个比较器全部连接同一个运行时 `.sort_dir(sort_dir)`；
- 不存在 `sort8_asc*`、`sort8_desc*` 或其他方向专用完整网络模块；
- Yosys `select -assert-none t:$dlatch` 返回成功，且 `build/synth.json` 中没有 latch 单元；
- Yosys 统计显示 24 个参数化 `sort8_compare` 子模块，时序单元仅为输出寄存器对应的 161 个 `$_DFFE_PN0P_`。

最新机器可读结果见 `evidence/check_summary.json` 和 `evidence/final_run_console.txt`，完整仿真和综合日志见 `evidence/simulation.log`、`evidence/synthesis.log`，综合网表见 `evidence/sort8_stable_synth.v`。
