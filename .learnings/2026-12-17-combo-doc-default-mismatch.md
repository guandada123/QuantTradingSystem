# combo 文档写 bbr_sell_factor「默认 0.5」而代码是 0.3（2026-12-17）

## 现象

`services/signals/combo.py::_signal_combo_vwm_bbr` docstring：

```
BBR SELL: -bbr_weight * bbr_sell_factor（默认 0.5，止盈信号弱于趋势信号）
```

实现：

```python
bbr_sell_factor = params.get("bbr_sell_factor", 0.3)  # BBR 卖出贡献减半
```

同文件注释写「减半」（=0.5）也与 0.3 不符。历史：`616cf6c`（2026-06）引入时两处
就是 0.5（文档）/0.3（代码），`param_grids` 的网格是 `[0.2, 0.3, 0.5]`、
实盘默认（`get_daily_param_grid`）取 0.3。

## 修复（仅文档，数值零变动）

- docstring：`默认 0.5` → `默认 0.3`
- 行内注释：`BBR 卖出贡献减半` → `BBR 卖出贡献打折（非减半）`
- 加日期注释说明本次只修文档

不改数值的理由：0.3 已被 `param_grids`/实盘默认/测试（`bbr_sell_factor: 0.3`）三处
锁定；改代码会静默改变 combo 信号数（理论会多出 SELL）。

## 验证

- 仅注释/字符串改动，`test_signals.py` 114 passed（含 combo 6 例）
- 全量：1520 passed / 3 skipped，数值零变动
