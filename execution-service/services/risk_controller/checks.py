"""RiskController 检查 mixin：交易前风控、止损/止盈判定。"""

import logging
from datetime import datetime
from typing import Any

from sqlalchemy import text

from ..alert_utils import fire_alert
from .contracts import _RiskControllerContract

logger = logging.getLogger("services.risk_controller")


class _ChecksMixin(_RiskControllerContract):
    """交易前风控、止损/止盈判定"""

    def pre_trade_check(
        self, ts_code: str, direction: str, quantity: int, price: float, *, preview: bool = False
    ) -> dict[str, Any]:
        """
        订单保留原有记录和通知。HTTP 查询固定使用 preview=True。
        返回：{allowed: bool, risk_level: str, risks: [], recommendation: str}
        """
        risks = []

        if not self.db:
            return {
                "allowed": True,
                "risk_level": "LOW",
                "risks": [],
                "recommendation": "PASS",
                "timestamp": datetime.now().isoformat(),
            }

        # 获取账户信息
        account = (
            self.db.execute(
                text(
                    "SELECT total_assets, available_cash, market_value FROM accounts WHERE account_id = :aid"
                ),
                {"aid": self.account_id},
            )
            .mappings()
            .fetchone()
        )

        if not account:
            risks.append(f"账户 {self.account_id} 不存在")
            return self._build_result(risks)

        total_assets = float(account["total_assets"])
        available_cash = float(account["available_cash"])

        # 获取所有持仓
        positions = (
            self.db.execute(
                text(
                    "SELECT ts_code, total_quantity, market_value, cost_price, current_price "
                    "FROM positions WHERE account_id = :aid"
                ),
                {"aid": self.account_id},
            )
            .mappings()
            .fetchall()
        )
        position_count = len(positions)

        if direction == "BUY":
            trade_amount = price * quantity

            # 1. 资金充足性检查
            if trade_amount > available_cash:
                risks.append(f"资金不足：需要{trade_amount:.2f}，可用{available_cash:.2f}")

            # 2. 单只仓位比例检查
            existing_mv = 0.0
            for p in positions:
                if p["ts_code"] == ts_code:
                    existing_mv = float(p["market_value"] or 0)
                    break
            new_ratio = (existing_mv + trade_amount) / total_assets if total_assets > 0 else 1
            if new_ratio > self.max_position_ratio:
                risks.append(f"仓位超标：{new_ratio * 100:.1f}% > {self.max_position_ratio * 100}%")

            # 3. 持仓数量检查
            is_new_position = ts_code not in [p["ts_code"] for p in positions]
            if is_new_position and position_count >= self.max_total_positions:
                risks.append(
                    f"持仓数量超标：当前{position_count}只 >= 上限{self.max_total_positions}只"
                )

        elif direction == "SELL":
            # 检查是否有足够持仓可卖
            pos = (
                self.db.execute(
                    text(
                        "SELECT available_quantity FROM positions WHERE ts_code = :tc AND account_id = :aid"
                    ),
                    {"tc": ts_code, "aid": self.account_id},
                )
                .mappings()
                .fetchone()
            )
            if not pos or int(pos["available_quantity"]) < quantity:
                avail = int(pos["available_quantity"]) if pos else 0
                risks.append(f"持仓不足：需要卖出{quantity}股，可用{avail}股")

        # 4. 当日亏损检查
        day_pnl = (
            self.db.execute(
                text("SELECT day_profit_loss FROM accounts WHERE account_id = :aid"),
                {"aid": self.account_id},
            )
            .mappings()
            .fetchone()
        )
        if day_pnl and day_pnl["day_profit_loss"] is not None:
            day_loss_ratio = (
                abs(float(day_pnl["day_profit_loss"])) / total_assets if total_assets > 0 else 0
            )
            if float(day_pnl["day_profit_loss"]) < 0 and day_loss_ratio > self.max_daily_loss:
                risks.append(
                    f"当日亏损超标：{day_loss_ratio * 100:.1f}% > {self.max_daily_loss * 100}%"
                )

        result = self._build_result(risks)

        # 查询只返回判断，订单路径仍记录和通知。
        if risks and not preview:
            self.log_risk_event(
                event_type="PRE_TRADE_CHECK",
                severity=result["risk_level"],
                ts_code=ts_code,
                description="; ".join(risks),
                action_taken=result["recommendation"],
            )
            # 飞书告警：风控拒绝交易
            if not result["allowed"]:
                try:
                    from services.feishu_alert import get_alert_service

                    alert_svc = get_alert_service()
                    fire_alert(
                        alert_svc.send_risk_triggered(
                            ts_code,
                            "交易风控拦截",
                            f"方向={direction}, 数量={quantity}, 原因: {'; '.join(risks)}",
                        )
                    )
                except Exception as e:
                    logger.debug(f"风控告警发送失败: {e}")

        return result

    def check_trade_risk(
        self, ts_code: str, action: str, quantity: int, account_info: dict[str, Any]
    ) -> dict[str, Any]:
        """
        检查交易风险（兼容旧接口，使用传入的account_info）
        返回：{allowed: bool, risk_level: str, risks: [], recommendation: str}
        """
        risks = []

        if action == "BUY":
            total_assets = account_info.get("total_assets", 0)
            current_position = account_info.get("positions", {}).get(ts_code, {})
            current_ratio = (
                current_position.get("market_value", 0) / total_assets if total_assets > 0 else 0
            )

            if current_ratio > self.max_position_ratio:
                risks.append(
                    f"仓位超标：{current_ratio * 100:.1f}% > {self.max_position_ratio * 100}%"
                )

        if action == "BUY":
            total_positions = account_info.get("total_positions", 0)
            if total_positions >= self.max_total_positions and ts_code not in account_info.get(
                "positions", {}
            ):
                risks.append(f"持仓数量超标：{total_positions} > {self.max_total_positions}")

        risk_level = "HIGH" if len(risks) > 1 else ("MEDIUM" if len(risks) == 1 else "LOW")
        allowed = risk_level != "HIGH"

        return {
            "allowed": allowed,
            "risk_level": risk_level,
            "risks": risks,
            "recommendation": "PASS" if allowed else "BLOCK",
            "timestamp": datetime.now().isoformat(),
        }

    def check_stop_loss(
        self, ts_code: str, cost_price: float, current_price: float
    ) -> dict[str, Any]:
        """检查是否需要止损

        边界口径：**达到即触发**（loss_ratio ≤ -stop_loss_ratio，含等号）。
        与 advanced_risk_rules.R1 的硬止损（current_price ≤ hard_stop_price）保持一致，
        也与 RiskConfig.stop_loss_hard_pct 的文档「收盘价 ≤ 成本*(1-此值)」一致。
        止损属保护性动作，取"达到即触发"可以避免恰好 -8.00% 时两层报出相反结论。
        """
        loss_ratio = (current_price - cost_price) / cost_price if cost_price > 0 else 0

        if loss_ratio <= -self.stop_loss_ratio:
            return {
                "triggered": True,
                "action": "STOP_LOSS",
                "ts_code": ts_code,
                "loss_ratio": abs(loss_ratio),
                "message": f"触发止损：亏损{abs(loss_ratio) * 100:.1f}% ≥ {self.stop_loss_ratio * 100}%",
            }
        return {"triggered": False, "action": "HOLD", "ts_code": ts_code}

    def check_take_profit(
        self, ts_code: str, cost_price: float, current_price: float
    ) -> dict[str, Any]:
        """检查是否需要止盈"""
        profit_ratio = (current_price - cost_price) / cost_price if cost_price > 0 else 0

        if profit_ratio > self.take_profit_ratio:
            return {
                "triggered": True,
                "action": "TAKE_PROFIT",
                "ts_code": ts_code,
                "profit_ratio": profit_ratio,
                "message": f"触发止盈：盈利{profit_ratio * 100:.1f}% > {self.take_profit_ratio * 100}%",
            }
        return {"triggered": False, "action": "HOLD", "ts_code": ts_code}
