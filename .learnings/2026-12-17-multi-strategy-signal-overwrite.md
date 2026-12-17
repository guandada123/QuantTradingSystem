# 多策略同日信号「最后写入者胜」→ 结果依赖策略顺序（2026-12-17）

## 现象

`services/backtest_engine_v2/data_prep.py::_build_bt_indices`：

```python
for strategy in self.config.strategies:
    for idx, row in enumerate(market_data):
        if idx < len(sigs) and sigs[idx] != 0:
            signal_index[ts_code][d] = sigs[idx]      # 直接覆盖，无冲突判定
```

多策略合并回测（`config.strategies=["ma-cross","macd"]`）时，同日两策略给出
相反方向（实测 20240312：ma-cross=+1、macd=-1），**后遍历到的策略覆盖前者**。

实测：同数据换 strategies 顺序得到不同收益
`-0.056583`（ma-cross,macd） vs `-0.058119`（macd,ma-cross）。
金标里的 `["ma-cross","rsi"]` 恰好从未同日冲突，所以一直没暴露。

## 修复（data_prep.py）

按日聚合各策略非零信号：
- 只有一个方向 → 取该值
- 两个方向都有（冲突）→ 置 0（不交易，宁可错过不可做错）
- 单策略行为完全不变（只有一个方向）

## 验证

- `test_multi_strategy_order_invariant`：`["ma-cross","macd"]` 与 `["macd","ma-cross"]`
  total_return 与成交序列逐位相等
- `test_multi_strategy_same_direction_still_trades`：同向信号仍产生交易（未误伤）
- 金标 `["ma-cross","rsi"]` 数值不变（该对策略无同日冲突）
- 全量：1509 passed, 3 skipped

## 影响范围

- 引擎级多策略合并回测（直接传 `strategies=[s1,s2]`）：冲突日不再交易，且顺序无关
- API `POST /backtest/run` 的多策略是逐策略分开跑并各自对比，不经过合并索引 → 不受影响
