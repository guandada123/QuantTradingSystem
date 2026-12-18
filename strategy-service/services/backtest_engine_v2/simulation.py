"""回测引擎模拟 mixin：逐日交易模拟、买卖执行、清仓与净值曲线补充。"""

from __future__ import annotations

from datetime import datetime

from .contracts import _BacktestEngineContract
from .models import TradeRecord


class _SimulationMixin(_BacktestEngineContract):
    """逐日模拟与交易执行"""

    def _run_bt_simulation(
        self,
        data: dict[str, list[dict]],
        common_dates: list[str],
        date_index: dict[str, dict[str, dict]],
        signal_index: dict[str, dict[str, int]],
        regime_index: dict[str, dict[str, float]] | None = None,
    ):
        """逐日模拟交易

        2026-12-18（A2，修复 F1 同 bar 收盘成交）：信号在 t 日收盘后生成，
        **不能**再用 t 日收盘价成交。改为：
          - `signal[t]` 只在下一根「实际可交易 bar」（非停牌/vol>0）的**开盘价**成交；
          - 停牌/无量 bar 不成交，待成交信号顺延到下一可交易 bar；
          - 末日信号没有下一根 bar → 不成交；
          - 开盘价触及涨停（买不到）/跌停（卖不出）→ 该笔作废，不追单；
          - 买入的 L1 仓位乘数取信号日 t 的 regime（execution bar 的 regime 依赖当日
            收盘，开盘时不可得，取 t+1 会引入新的未来函数）。
        """
        prev_closes: dict[str, float] = {}
        # {ts_code: {"signal": 1|-1, "regime_mult": float}}，等待下一根可交易 bar 开盘执行
        pending: dict[str, dict] = {}
        for date in common_dates:
            day_data = date_index.get(date, {})

            for ts_code in data:
                if ts_code not in day_data:
                    continue

                row = day_data[ts_code]
                close = float(row["close"])
                # 旧数据/合成数据可能没有 open 列 → 退化为 close（不改变缺失字段时的可运行性）
                open_price = float(row.get("open", close))
                prev_close = prev_closes.get(ts_code, float(row.get("pre_close", close)))

                # 停牌/无成交日：即便价格满足信号也不得成交（disc-20261013-02）。
                # 只更新 prev_closes 后 continue；已有待成交信号保留，顺延到下一可交易 bar。
                if self._executor.check_suspended(float(row.get("vol", 0) or 0)):
                    prev_closes[ts_code] = close
                    continue

                # 1) 先执行上一根 bar 留下的待成交信号：开盘价成交 + 开盘价涨跌停检查
                order = pending.pop(ts_code, None)
                if order is not None:
                    if order["signal"] == 1:
                        can_buy_open, _ = self.check_limit(open_price, prev_close)
                        if can_buy_open:
                            self._execute_buy(ts_code, open_price, date, order["regime_mult"])
                    elif order["signal"] == -1:
                        _, can_sell_open = self.check_limit(open_price, prev_close)
                        if can_sell_open:
                            self._execute_sell(ts_code, open_price, date)

                # 2) 当日收盘信号只登记为待成交，不在当日成交
                sig = signal_index.get(ts_code, {}).get(date, 0)
                if sig == 1:
                    # L1 市场状态仓位乘数（信号日 t 的值）
                    regime_mult = 1.0
                    if self.config.regime_filter and regime_index:
                        regime_mult = regime_index.get(ts_code, {}).get(date, 1.0)
                    pending[ts_code] = {"signal": 1, "regime_mult": regime_mult}
                elif sig == -1:
                    pending[ts_code] = {"signal": -1, "regime_mult": 1.0}

                prev_closes[ts_code] = close

            # 记录当日组合净值
            portfolio_value = self.cash
            for ts_code, pos in self.positions.items():
                if ts_code in day_data:
                    portfolio_value += pos["qty"] * float(day_data[ts_code]["close"])
                else:
                    # 当日无行情行：用最后一个可观测收盘价（没有历史时才退回成本价）
                    last_close = prev_closes.get(ts_code)
                    portfolio_value += pos["qty"] * (
                        last_close if last_close is not None else pos["cost_price"]
                    )

            self.daily_values.append(
                {
                    "date": date,
                    "nav": portfolio_value / self.config.initial_cash,
                    "value": portfolio_value,
                }
            )

    def _finalize_bt_positions(
        self,
        date_index: dict[str, dict[str, dict]],
        common_dates: list[str],
        benchmark_data: list[dict],
    ):
        """期末清仓所有「可卖」持仓（不再绕过 T+1 / 停牌零量 / 跌停）。

        2026-12-18（A3，修复 F2）：原实现在最后一日模拟后对全部持仓调用
        `_execute_sell(..., force=True)`，无视 T+1、当日零成交（停牌）与跌停限制，
        会产生当日买入当日卖出、停牌股按收盘价卖出、跌停价卖出等不可成交记录。
        现改为：只有「最后一日有行情行、非停牌/零成交、未跌停、非当日买入」的持仓
        才清仓；卖不出的持仓保留，由 `_sync_final_nav` 按末日可观测收盘价计量。
        """
        if not common_dates:
            return
        last_date = common_dates[-1]
        last_data = date_index.get(last_date, {})
        for ts_code in list(self.positions.keys()):
            row = last_data.get(ts_code)
            if row is None:
                continue  # 末日无行情行（停牌无行）→ 不可卖，保留持仓
            if self._executor.check_suspended(float(row.get("vol", 0) or 0)):
                continue  # 零成交/停牌 → 不可卖，保留持仓
            last_price = float(row["close"])
            prev_close = self._last_observable_close(ts_code, date_index, common_dates[:-1])
            if prev_close is None:
                prev_close = float(row.get("pre_close", last_price))
            _, can_sell = self.check_limit(last_price, prev_close)
            if not can_sell:
                continue  # 收盘跌停 → 卖不出，保留持仓
            if not self.check_t1(ts_code, last_date):
                continue  # 当日买入受 T+1 限制 → 保留持仓
            self._execute_sell(ts_code, last_price, last_date)

    @staticmethod
    def _last_observable_close(
        ts_code: str,
        date_index: dict[str, dict[str, dict]],
        dates: list[str],
    ) -> float | None:
        """该标的在给定日期序列中最后一个可观测收盘价；没有任何行情行时返回 None。"""
        for date in reversed(dates):
            row = date_index.get(date, {}).get(ts_code)
            if row is not None:
                return float(row["close"])
        return None

    def _sync_final_nav(self, date_index: dict[str, dict[str, dict]], common_dates: list[str]):
        """期末清仓后把最后一日净值回写为清仓后组合价值

        2026-12-17 修复：`_finalize_bt_positions` 在最后一日模拟之后强制清仓，
        滑点/佣金/印花税已扣现金并写入成交记录，但最后一条 daily_values 是清仓前
        （按收盘价市值）记录的 → 收益曲线期末值高于清仓后真实现金（max_drawdown /
        年化 / 夏普同样受影响）。这里以清仓后现金 + 剩余持仓市值重算最后一日。

        2026-12-18（A3）：末日无该标的行情行时，不再用 `cost_price` 兜底（成本价
        不是可观测价）；改为回退到该标的最后一个可用收盘价，整个区间都无行情行
        时才退回 `cost_price`。
        """
        if not common_dates or not self.daily_values:
            return
        last_date = common_dates[-1]
        if self.daily_values[-1].get("date") != last_date:
            return
        last_data = date_index.get(last_date, {})
        value = self.cash
        for ts_code, pos in self.positions.items():
            row = last_data.get(ts_code)
            if row is not None:
                price = float(row["close"])
            else:
                last_price = self._last_observable_close(ts_code, date_index, common_dates[:-1])
                price = last_price if last_price is not None else float(pos["cost_price"])
            value += pos["qty"] * price
        self.daily_values[-1]["value"] = value
        self.daily_values[-1]["nav"] = value / self.config.initial_cash

    def _enrich_equity_curve(self, bench_nav: list[float]):
        """补充净值曲线中的回撤和基准净值字段"""
        peak = 0.0
        for i, dv in enumerate(self.daily_values):
            nav = dv["nav"]
            peak = max(peak, nav)
            dv["drawdown"] = (peak - nav) / peak if peak > 0 else 0.0
            dv["benchmark_nav"] = bench_nav[i] if i < len(bench_nav) else 1.0

    def _execute_buy(self, ts_code: str, price: float, date: str, regime_mult: float = 1.0):
        """执行买入操作

        Args:
            ts_code: 股票代码
            price: 当前价格
            date: 交易日期
            regime_mult: 市场状态仓位乘数（L1 过滤，默认 1.0=全仓）
        """
        # 检查持仓数量限制
        if len(self.positions) >= self.config.max_positions and ts_code not in self.positions:
            return

        # 计算可用资金（按最大仓位比例 * 市场状态乘数）
        max_amount = self.config.initial_cash * self.config.position_size * regime_mult
        # 已有持仓则跳过
        if ts_code in self.positions:
            return

        exec_price = self.apply_slippage(price, "BUY")
        buy_qty = int(min(self.cash * 0.95, max_amount) / exec_price / 100) * 100

        if buy_qty <= 0:
            return

        amount = buy_qty * exec_price
        commission = self.calc_commission(amount)
        total_cost = amount + commission

        if total_cost > self.cash:
            return

        self.cash -= total_cost
        self.positions[ts_code] = {
            "qty": buy_qty,
            "cost_price": exec_price,
            # 2026-12-17：单笔回合盈亏须扣买入佣金（现金账已扣，TradeRecord.pnl 原漏扣）
            "buy_commission": commission,
            "buy_date": date,
        }
        self.buy_date_map[ts_code] = date
        self.total_trade_amount += amount

        slippage_cost = abs(exec_price - price) * buy_qty
        self.trades.append(
            TradeRecord(
                date=date,
                ts_code=ts_code,
                direction="BUY",
                price=exec_price,
                quantity=buy_qty,
                amount=amount,
                slippage_cost=slippage_cost,
                commission=commission,
                tax=0.0,
            )
        )

    def _execute_sell(self, ts_code: str, price: float, date: str):
        """执行卖出操作

        Args:
            ts_code: 股票代码
            price: 当前价格
            date: 交易日期

        2026-12-18（A3）：移除 `force` 参数及 T+1 绕过，所有卖出路径（含期末清仓）
        一律受 T+1 约束；清仓是否可卖由 `_finalize_bt_positions` 先判定。
        """
        if ts_code not in self.positions:
            return

        # T+1 检查
        if not self.check_t1(ts_code, date):
            return

        pos = self.positions[ts_code]
        exec_price = self.apply_slippage(price, "SELL")
        sell_qty = pos["qty"]
        amount = sell_qty * exec_price
        commission = self.calc_commission(amount)
        tax = self.calc_tax(amount, "SELL")

        net_revenue = amount - commission - tax
        self.cash += net_revenue
        self.total_trade_amount += amount

        # 计算盈亏（买入佣金计入回合成本，与现金账口径一致）
        cost_basis = pos["cost_price"] * sell_qty + float(pos.get("buy_commission", 0.0))
        pnl = net_revenue - cost_basis

        # 持仓天数
        try:
            buy_dt = datetime.strptime(pos["buy_date"], "%Y%m%d")
            sell_dt = datetime.strptime(date, "%Y%m%d")
            hold_days = (sell_dt - buy_dt).days
        except (ValueError, TypeError):
            hold_days = 0

        slippage_cost = abs(price - exec_price) * sell_qty
        self.trades.append(
            TradeRecord(
                date=date,
                ts_code=ts_code,
                direction="SELL",
                price=exec_price,
                quantity=sell_qty,
                amount=amount,
                slippage_cost=slippage_cost,
                commission=commission,
                tax=tax,
                pnl=pnl,
                hold_days=hold_days,
            )
        )

        del self.positions[ts_code]
        if ts_code in self.buy_date_map:
            del self.buy_date_map[ts_code]
