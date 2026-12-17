# 回合盈亏漏扣买入佣金（2026-12-17）

## 现象

`services/backtest_engine_v2/simulation.py`：

- `_execute_buy` 从现金扣除 `amount + commission`，但持仓只记 `cost_price=exec_price`（未包含买入佣金）。
- `_execute_sell` 计算 `pnl = net_revenue - cost_price * qty`，只扣了卖出佣金与印花税，**漏扣买入佣金**。
- 后果：总收益/净值曲线正确（现金账已扣），但逐笔 `TradeRecord.pnl`、`win_rate`、`profit_factor`
  口径不一致且偏乐观。

## 修复

- `_execute_buy` 在持仓字典记录 `buy_commission = commission`。
- `_execute_sell` 的回合成本改为 `cost_price * qty + buy_commission`，`pnl = net_revenue - cost_basis`。

## 回归判据（test_backtest_pnl_costs.py）

- 无滑点、佣金率 0.0003、印花税 0.001：10 元买 9500 股（佣金 28.5），11 元卖出：
  `sell.pnl == 9335.65`（= 卖出净额 − 买入金额 − 买入佣金）。
- 完整回合后 `cash - initial_cash == sell.pnl`（现金账与逐笔口径一致）。

## 金标更新

`MA_CROSS_GOLDEN["profit_factor"]` 0.505033 → 0.485531；三笔 SELL pnl 各减对应买入佣金；
`total_return`/`win_rate`/`total_trades` 不变。
