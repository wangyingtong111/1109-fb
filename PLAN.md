# 分段有符号修正量课程（Alectryon + Coq）实施计划

## 背景约束（已实测）
- Coq 8.20.1 可用；`coqc` 正常，但 `sertop`/`coqtop` 在沙箱默认 cwd 下
  因无法枚举当前目录而无法绑定 `Coq.` 前缀（`Synterp.UnmappedLibrary`）。
- 解决：自定义 SerAPI 驱动，把子进程 cwd 改为工具根目录
  （`coqc -where` 的上两级），sertop 即完全正常。
- Alectryon 2.0.0 本地源码可导入，支持 JSON 管线与文件缓存。

## 交付物
1. `segmented/` 课程工程
   - `SegmentedFolds.v`：有限段通用理论（每段独立输入/条件/结论）
   - `segments.json`：分段输入数据（含空段、重复修正量、互相抵消段等）
   - `build_lesson.py`：驱动生成（求值 + 证明 + 缓存 + HTML）
   - 生成的 `.v` / `.json` 证据 / `.html` 课程页
2. 每段独立的可引用证明状态（lemma 名、具体值、pass/fail 隔离）
3. 内容寻址缓存：改一段只重算该段
4. 200 条短输入基准（<15s，证据 <12MiB）与重开校验
