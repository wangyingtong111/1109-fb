# 热扩散稳态修正的粗层构造复用工作流（问题 74923）

本目录在 PyAMG 检出之上新增了一套**自包含、可复跑、带量化证据**的 Python
求解流程，对应题目描述的场景：时间依赖热扩散模型逐轮更新一小段材料系数并
重复求稳态修正；绝大多数轮次只做微小局部改动，可复用已构造的 AMG 粗层结构；
某一轮参数改动极小却使唯一“闸门”从导通跨到近绝缘，沿用旧粗层状态会明显
变慢，经收敛确认后必须新建状态；非法系数轮被拒绝且不破坏上一轮；同一材料
参数还要用另一组初值复核同一离散系统；上百轮的峰值内存不得按轮保留整份
粗层，并用原生 AddressSanitizer 给出生命周期证据。

所有数值均为本机真实运行结果（确定性单线程、固定随机种子），一键复跑：

```powershell
.\.venv\Scripts\python.exe -B run_thermal_demo.py all
```

或只跑验收测试：

```powershell
.\.venv\Scripts\python.exe -B -m pytest -o addopts= -p no:cacheprovider -q tests/test_thermal_reuse.py
```

最近一次完整运行：**9 项闸门全部 PASS**（`results/thermal_report.json`），
7 个 pytest 用例全部通过（约 8 秒），仓库自带启动测试
`pyamg/krylov/tests/test_krylov.py` 与
`pyamg/aggregation/tests/test_tentative.py` 共 13 项全部通过。

## 1. 物理模型与参数序列

`thermal_reuse/model.py` 实现单元中心有限体积离散的二维稳态热传导
`A(k) T = b`（float64，对称 CSR，向量组装 + 连通分量用 SciPy Csgraph）：

- 区域 `nx×ny`（默认演示 120×80 = 9600 自由度），左边界 `T_hot=100`
  （Dirichlet），右边界 `T_cold=0`，上下边界绝热。
- 域中央有一道竖向切割，左右两个腔室之间**只有一条窄闸门**
  （默认中央 8 个面）相连；另有一个 6×6 的局部材料块 `seg_k`，用于
  “绝大多数步只改一小段材料系数”。
- 闸门导热系数由控制参数 `gate_q` 经陡峭阈值律驱动：
  `k_g(q) = k_closed + (k_open-k_closed)·0.5·(1+tanh((q-q_c)/eps))`，
  `q_c=0.5, eps=5e-6, k_open=1, k_closed=1e-8`。`q` 跨过 `q_c` 的
  `Δq=2e-4` 级微小改动，使闸门系数从 `1` 落到 `1e-8`，离散导通图从
  全连通（1 个连通分量）变为 18 个分量（两腔 + 16 个近绝缘闸门单元），
  即“变化很少却从导通跨到近绝缘”。
- 关键传热量 `Q_key` 取**闸门平面内部面通量之和**
  `Σ g_face (T_left-T_right)`：即使在近绝缘轮，局部温差仍为 O(10–100)，
  避免了用热边界 `100-T_boundary` 相消导致的度量失真；稳态下它与热端
  输入通量严格守恒（开放轮二者均为约 44.89）。

规范参数序列（`thermal_reuse/workflow.py::canonical_sequence`）与实测决策：

| 轮次 | 参数 | 事件 | 外部可见决策 | 实测 Q 相对误差 |
|---|---|---|---|---|
| R00 | `gate_q=0.50030, seg_k=1.00` | 基线，全新构造 G0 | `initial_fresh` | `8.17e-14` |
| R01 | `gate_q=0.50020, seg_k=0.99` | 相邻微小改动 #1 | `reuse_confirmed`（探针 ρ_tail=0.341） | `7.83e-14` |
| R02 | `gate_q=0.50010, seg_k=0.98` | 相邻微小改动 #2 | `reuse_confirmed`（ρ_tail=0.341） | `8.04e-14` |
| R03 | `seg_k=0.98` 但 `gate_k_override=-2.0` | 非法负系数 | `rejected`（构造前拒绝，R02 仍可查） | — |
| R04 | `gate_q=0.49990, seg_k=0.98` | 阈值跨越：导通→近绝缘 | `rebuild_after_connectivity_confirmation`（旧粗层探针 ρ=0.723；盲复用 V 周期 62 次 vs 全新 34 次，比值 1.82） | `1.65e-13` |
| R05 | `gate_q=0.49980, seg_k=0.97` | 跨越后合法微调，复用新 G1 | `reuse_confirmed`（ρ=0.552） | `1.49e-13` |
| R06-DUAL | 与 R04 完全相同参数 | 第二组初值复核 | `dual_initial_check`（矩阵指纹一致；解相对差 `1.94e-13`） | `1.14e-13` |

所有轮次的关键传热量相对**全新组装 + SuperLU 直接双精度求解**（并另建
全新 PyAMG 严格解交叉核对）的误差最大为 `1.65e-13`，远低于 `1e-6` 门槛。

## 2. 复用与“确认需要新状态”的机制

`thermal_reuse/hierarchy.py`：

- `build_fresh_hierarchy(A)`：每轮完全新建
  `pyamg.smoothed_aggregation_solver`（强度图、聚合、tentative/平滑延拓、
  各层 Galerkin 算子、光滑子计划）——这是“构造工作”的完整成本。
- `refresh_reused_hierarchy(ml, A_new)`：微改轮**保留已构造的 `P/R`
  结构**，仅替换细层矩阵，并对每一层做 `A_c = R A P` 刷新粗算子；同时
  清掉默认 `pinv` 粗求解器缓存的伪逆，杜绝旧 factorization 被复用。
  180×120 网格下刷新约 3 ms，而全新构造约 33–44 ms。
- `probe_reuse(ml, b, cycles=20)`：固定预算的 V 周期探针，记录完整残差
  曲线与尾部收敛因子 `rho_tail`，作为“复用是否仍健康”的客观证据。
- `solve_with_hierarchy(...)`：以该 AMG 层次为 CG 预条件、`tol=1e-13`
  求解，保证近绝缘小通量的精度（生产轮 CG 迭代约 13–14 次）。

`thermal_reuse/workflow.py` 的 `ThermalReuseWorkflow` 每轮产出
`RoundRecord`，决策状态对外部完全可见（`results/round_ledger.csv`、
`results/round_ledger.json`、`results/scenario_table.txt`）：

1. 先 `RoundParams.validate()`：非有限或 `<=0` 的系数抛
   `InvalidCoefficientError`，**在任何组装/构造/状态变更之前**拒绝；
   注册表只追加一条 `rejected` 记录，活动代与 `last_accepted` 不变。
2. 用系数场计算连通签名 `[gate_active, n_components, n_active_edges]`。
   签名不变（R01/R02/R05）→ 先走复用刷新 + 探针；探针尾部收敛因子相对
   基线健康则记 `reuse_confirmed`，否则升级为全新构造
   `rebuild_after_unhealthy_probe`。
3. 签名翻转（R04）→ 建议 `rebuild_recommended_connectivity_change`，
   仍真实执行旧层次的复用探针与到容差的盲复用诊断（保存迭代数/残差/通量
   证据），随后释放旧代（`del + gc.collect()`）、全新构造 G1，再跑新层次
   探针与生产求解，记 `rebuild_after_connectivity_confirmation`。
   实测旧层次 V 周期 62 次才到 `1e-11`，新层次 34 次（约 1.82× 差距），
   固定 20 周期探针残差也显著更差——“沿用上一轮粗层状态收敛缓慢”被
   定量复现，重建后恢复正常。

也可以显式选择策略：`ThermalReuseWorkflow(..., reuse_enabled=False)`
即每步全新构造；底层 `build_fresh_hierarchy` /
`refresh_reused_hierarchy` 可直接在自己的流程中调用。

## 3. 用该轮数据复查原来的解

每个接受轮都把**精确 CSR 系统（`A` 的 indptr/indices/data/shape、`b`）、
解向量、闸门通量与几何、参数与指纹**归档到 `results/rounds/<R>.npz` 与
`<R>.json`（`thermal_reuse/registry.py::RoundRegistry.archive_round`）。
复查有两种方式：

```powershell
# 用归档矩阵 + 归档解重算残差/通量，并用 SuperLU 对归档 A 重新双精度求解
.\.venv\Scripts\python.exe -B run_thermal_demo.py --results-dir results recheck R04
.\.venv\Scripts\python.exe -B run_thermal_demo.py --results-dir results recheck all
```

`recheck_round` 还会用归档参数重新组装并比对 SHA-256 指纹。最近结果：
6 个归档轮全部 `passed=true`，Q 相对误差 `8e-14 ~ 1.65e-13`，相对残差
约 `1e-13`，指纹全部一致（`results/recheck_report.json`）。

## 4. 同一参数的第二组初值

R06-DUAL 使用与 R04 完全相同的 `RoundParams(gate_q=0.49990, seg_k=0.98)`，
初值换成确定性的光滑随机场（`second_initial_guess`，固定种子
`20261209`）。流程在独立模型实例中重新组装，比对
`matrix_fingerprint`（CSR 存储 + b 的 SHA-256）：

- 指纹与 R04 完全一致 → 比较的是**同一个离散系统**；
- 两组初值（零初值 CG 13 次 / 第二初值 CG 14 次）收敛到同一解，
  相对差 `1.94e-13`、Q 误差 `1.14e-13`。

## 5. 构造时间节省（≥30%）

`run_timing_benchmark`（默认 180×120、4 个微改步、5 次重复取中位数）
公平对比两条路径，组装时间两条路径都计入：

- 每步新建：累计构造中位 `0.2846 s`（组装 + 完整 AMG 构造）；
- 复用刷新：累计 `0.0827 s`（组装 + Galerkin 刷新）；
- **累计构造节省 70.9%**（门槛 30%）；仅看层次构造/刷新节省
  `90.1%`；即使把 R00 基线一次性构造摊进去，仍节省 `55.7%`。
- 规范序列内 R01+R02 的现场统计：新鲜等价累计 `0.0796 s` vs 复用
  `0.0215 s`，节省 `72.9%`。

原始逐次数据见 `results/timing_benchmark.json`。计时受共享机器负载影响，
但裕量很大；pytest 中使用较小网格（140×100、3 次重复）仍断言
`>=30%` 与 setup-only `>=50%`。

## 6. 上百轮内存有界性 + 原生 ASan 生命周期证据

Python 侧 `run_memory_stress` 连续跑 **120 轮**（5 个非法轮、4 次连通性
重建、110 次复用，网格 72×54）：

- `RoundRegistry` 只存元数据/指标与磁盘归档，**`retained_hierarchy_count=0`**；
  工作流任意时刻只持有 1 个活动层次代，重建前先释放旧代；
- 活动粗层字节数 120 轮恒定为 `620,552 B`（不随轮数增长）；
- 进程 RSS 首 10 轮中位 `68.8 MB` → 末 10 轮 `69.3 MB`，漂移 `0.44 MB`，
  线性斜率 `0.0055 MB/轮`，峰值 `72.8 MB`；`tracemalloc` 峰值 `3.04 MiB`。
  详见 `results/memory_stress.json` 与 `results/stress_ledger.json`。

原生侧 `thermal_reuse/native/coarse_lifecycle.cpp` 用题目环境提供的
LLVM/MinGW `clang++ 23.1.7` 以 `-std=c++17 -fsanitize=address
-fno-omit-frame-pointer -g -O1` 编译（`thermal_reuse/native_probe.py`
自动定位工具链：优先 `GSB_CLANGXX`，其次
`E:\GSB\lowlevel-formal-20261209\tools\llvm\llvm-mingw-...\bin\clang++.exe`，
再查 PATH），以 120 轮镜像同一保留策略：

- 每代 4 个粗层块（值+索引数组，约 `2,592,000 B`）；复用轮原地触碰、
  **不分配新粗层**（日志 `EVENT reuse ... allocation=none`，带校验和）；
- 重建轮先 `release` 旧代（`delete[]` 全部块）再 `acquire` 新代；非法轮
  在分配前拒绝并保持 `last_good_round`；
- 结果（`results/asan_lifecycle.log` / `.json`）：`acquire_blocks=20`
  （5 代×4）、`release_blocks=16`（4 个旧代）、
  `peak_live_blocks=4`、`peak_live_bytes=2,592,000` 恰好等于**一代**
  粗层；若按“每轮保留整份粗层”的反事实策略则需
  `298,080,000 B`（约 115 倍）；`invariant=OK`、进程退出码 0、
  ASan 无任何报错。
- 同二进制 `--canary` 模式执行一次故意的堆越界读，ASan 如实报告
  `heap-buffer-overflow` 及指向 `coarse_lifecycle.cpp:240` 的栈
  （`results/asan_canary.log`，退出码 1），证明该 ASan 构建确实在对
  生命周期数组做原生插桩。注：此 Windows clang/ASan 运行时不支持
  LeakSanitizer（启动即提示 `detect_leaks is not supported`），探针
  自身配对释放全部内存，干净运行无 ASan 诊断。

## 7. 文件清单

- `thermal_reuse/model.py`：阈值材料律、有限体积组装、指纹、连通签名、通量。
- `thermal_reuse/hierarchy.py`：全新构造、P/R 结构复用刷新、探针、CG 求解。
- `thermal_reuse/registry.py`：轮次记录、CSV/JSON 台账、npz 归档与加载。
- `thermal_reuse/workflow.py`：规范序列、决策/确认、独立双精度核对、
  双初值试验、复查、计时基准、120 轮压力、9 项闸门汇总。
- `thermal_reuse/cli.py` 与 `run_thermal_demo.py`：命令行入口
  （`all|scenario|timing|stress|asan|recheck`）。
- `thermal_reuse/native/coarse_lifecycle.cpp`：原生 ASan 生命周期证人程序；
  `thermal_reuse/native_probe.py`：编译/运行/解析。
- `tests/test_thermal_reuse.py`：7 个验收测试（含全部量化门槛）。
- `results/`：全部运行证据（统一报告 `thermal_report.json`、台账、
  计时/压力/复查 JSON、ASan 日志、`rounds/` 归档）。

未修改 `pyamg/` 包内任何上游代码；本方案是在 PyAMG 5.4.1 之上新增的
独立包与测试，使用环境中已预编译的 `pyamg/amg_core/*.pyd`（cp312）。

## 8. 复现命令与环境

```powershell
# 完整证据流水线（约 12-20 秒，含 ASan 编译）
.\.venv\Scripts\python.exe -B run_thermal_demo.py all

# 分阶段
.\.venv\Scripts\python.exe -B run_thermal_demo.py scenario
.\.venv\Scripts\python.exe -B run_thermal_demo.py timing
.\.venv\Scripts\python.exe -B run_thermal_demo.py stress
.\.venv\Scripts\python.exe -B run_thermal_demo.py asan
.\.venv\Scripts\python.exe -B run_thermal_demo.py --results-dir results recheck all

# 验收测试
.\.venv\Scripts\python.exe -B -m pytest -o addopts= -p no:cacheprovider -q tests/test_thermal_reuse.py
```

包导入时将 `OMP/OPENBLAS/MKL_NUM_THREADS` 置为 1（若外部已设置则保留），
以保证计时与残差历史可复现；运行依赖 numpy 2.x、scipy 1.18、pytest、
psutil（均在准备环境中）与 PyAMG 预编译扩展。ASan 阶段需要上述
LLVM/MinGW clang++；缺失时该测试自动 `skip`，其余闸门不受影响。
