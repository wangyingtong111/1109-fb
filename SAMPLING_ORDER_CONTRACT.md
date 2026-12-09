# 采样记录稳定排序契约

本工作区新增独立的 `sampling_order.py` 与 `tests/test_sampling_order.py`，不修改 Alectryon 既有代码。

## 契约

排序结果必须同时满足四项可独立判定的条件：

1. `record_id` 唯一且输入、输出编号集合一致。
2. 按完整记录身份比较时，输入与输出的元素及出现次数相同；这是置换事实。
3. 输出的 `sort_key` 非递减，因此排序键不同的旧记录仍按键排序。
4. 对同一个 `sort_key`，输出中的 `record_id` 相对顺序必须与输入插入顺序一致。

置换成立只说明记录没有丢失或重复，不能证明同键编号次序被保留。因此校验报告把
`permutation_ok` 与 `tie_order_ok` 分开；即使置换检查通过，同键交换仍会产生
`same_key_order_violation` 并使整组失败。

## 复跑

```powershell
python -m pytest tests/test_sampling_order.py -q
python -m unittest discover -s tests
python -m sampling_order
python -m sampling_order --check-published
```

默认批次包含 200 条记录，分为空输入、单条、27 条异键、两条同键同值不同编号、
64 条大量同键和 106 条混合重复键六个核验组。生成的机器证据位于
`evidence/sampling-order-report.json`。

也可以核验外部 JSON 批次：

```powershell
python -m sampling_order --input batch.json --output evidence/custom-report.json
```

输入支持三种形式：

```json
{
  "groups": {
    "empty": [],
    "same_key": [
      {"record_id": "S-1", "sort_key": "k", "value": {"x": 1}},
      {"record_id": "S-2", "sort_key": "k", "value": {"x": 1}}
    ]
  }
}
```

也支持 `{"groups": [{"name": "...", "records": []}]}` 或直接传入记录数组。

## 隔离与预算

- 每个分组独立执行并生成结论；一组抛出异常或违反契约不会中断其他分组。
- 内置突变对照会反转同键组，同时保持置换成立；校验器必须报告
  `same_key_failure`，而空组和异键组仍通过。
- 当前 16 个测试全部通过；200 条记录的完整 CLI 墙钟约 0.31 秒（含 Python
  启动），证据约 9.2 KiB，分别低于 15 秒和 16 MiB 上限。
- `python -m sampling_order --check-published` 会重算契约摘要并与已发布证据的
  `contract_digest` 比较，可在干净检出中重复确认。
