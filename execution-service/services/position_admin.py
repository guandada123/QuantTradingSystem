"""
持仓查询、批量价格刷新与已实现盈亏汇总

从 position_manager 拆分（与 order_admin 对称），由 PositionManager 门面委托调用。
"""

from typing import Any

from core.constants import DEFAULT_ACCOUNT_ID
from sqlalchemy import text
from sqlalchemy.orm import Session


class PositionAdmin:
    """持仓只读查询与报表汇总"""

    def __init__(self, db: Session, account_id: str = DEFAULT_ACCOUNT_ID):
        self.db = db
        self.account_id = account_id

    def get_positions(self) -> list[dict[str, Any]]:
        """获取所有持仓"""
        rows = (
            self.db.execute(
                text("""
            SELECT ts_code, direction, total_quantity, available_quantity,
                   cost_price, current_price, market_value, profit_loss, profit_loss_ratio,
                   days_held, strategy_name, opened_at, updated_at
            FROM positions WHERE account_id = :aid AND total_quantity > 0
            ORDER BY market_value DESC
        """),
                {"aid": self.account_id},
            )
            .mappings()
            .fetchall()
        )

        return [dict(r) for r in rows]

    def update_position_prices(self, price_map: dict[str, float]) -> dict[str, Any]:
        """
        批量更新持仓价格
        price_map: {ts_code: current_price}

        实现：单次查询账户持仓 + 单条 UPDATE ... FROM (VALUES ...) 批量写入，
        派生字段（市值/盈亏/盈亏比例）在数据库内按 DECIMAL 口径计算，
        避免逐条 SELECT/UPDATE 的 N+1 往返及 Python 浮点中间误差。
        """
        if not price_map:
            return {"success": True, "updated_count": 0}

        positions = (
            self.db.execute(
                text(
                    "SELECT ts_code, total_quantity, cost_price FROM positions "
                    "WHERE account_id = :aid AND total_quantity > 0"
                ),
                {"aid": self.account_id},
            )
            .mappings()
            .fetchall()
        )

        updates = [
            (pos["ts_code"], float(price_map[pos["ts_code"]]))
            for pos in positions
            if pos["ts_code"] in price_map
        ]
        if not updates:
            self.db.commit()
            return {"success": True, "updated_count": 0}

        # 仅拼接占位符下标，值全部走绑定参数（无外部字符串进入 SQL 文本）
        value_rows: list[str] = []
        params: dict[str, Any] = {"aid": self.account_id}
        for idx, (ts_code, new_price) in enumerate(updates):
            params[f"tc{idx}"] = ts_code
            params[f"price{idx}"] = new_price
            value_rows.append(f"(CAST(:tc{idx} AS VARCHAR(10)), CAST(:price{idx} AS NUMERIC))")

        result = self.db.execute(
            text(f"""
            UPDATE positions AS p
            SET current_price = v.price,
                market_value = p.total_quantity * v.price,
                profit_loss = (v.price - p.cost_price) * p.total_quantity,
                profit_loss_ratio = CASE WHEN p.cost_price > 0
                                         THEN (v.price - p.cost_price) / p.cost_price
                                         ELSE 0 END,
                days_held = (CURRENT_DATE - p.opened_at::date),
                updated_at = CURRENT_TIMESTAMP
            FROM (VALUES {", ".join(value_rows)}) AS v(ts_code, price)
            WHERE p.account_id = :aid AND p.ts_code = v.ts_code AND p.total_quantity > 0
        """),  # noqa: S608 - 仅拼接绑定参数占位符下标，值全部走参数绑定
            params,
        )

        rowcount = getattr(result, "rowcount", None)
        updated_count = len(updates) if rowcount is None or rowcount < 0 else int(rowcount)

        self.db.commit()
        return {"success": True, "updated_count": updated_count}

    def get_realized_pnl_summary(self) -> dict[str, Any]:
        """汇总本账户数据库当日成交，包括未关联订单的记录。"""
        row = (
            self.db.execute(
                text("""
            SELECT
                COUNT(*) as total_trades,
                COALESCE(SUM(profit_loss), 0) as total_realized_pnl,
                COALESCE(SUM(CASE WHEN profit_loss > 0 THEN profit_loss ELSE 0 END), 0) as total_profit,
                COALESCE(SUM(CASE WHEN profit_loss < 0 THEN profit_loss ELSE 0 END), 0) as total_loss,
                COALESCE(SUM(CASE WHEN profit_loss > 0 THEN 1 ELSE 0 END), 0) as win_count,
                COALESCE(SUM(CASE WHEN profit_loss < 0 THEN 1 ELSE 0 END), 0) as loss_count,
                COALESCE(SUM(commission), 0) as total_commission,
                COALESCE(SUM(tax), 0) as total_tax,
                COUNT(*) FILTER (WHERE order_id IS NULL) as unlinked_count
            FROM trades
            WHERE account_id = :aid AND trade_date = CURRENT_DATE
        """),
                {"aid": self.account_id},
            )
            .mappings()
            .fetchone()
        )

        if not row or row["total_trades"] == 0:
            return {
                "total_trades": 0,
                "total_realized_pnl": 0,
                "total_profit": 0,
                "total_loss": 0,
                "win_count": 0,
                "loss_count": 0,
                "win_rate": 0,
                "total_commission": 0,
                "total_tax": 0,
                "unlinked_count": 0,
            }

        win_count = int(row["win_count"])
        total_trades = int(row["total_trades"])
        return {
            "total_trades": total_trades,
            "total_realized_pnl": round(float(row["total_realized_pnl"]), 2),
            "total_profit": round(float(row["total_profit"]), 2),
            "total_loss": round(float(row["total_loss"]), 2),
            "win_count": win_count,
            "loss_count": int(row["loss_count"]),
            "win_rate": round(win_count / total_trades, 4) if total_trades > 0 else 0,
            "total_commission": round(float(row["total_commission"]), 2),
            "total_tax": round(float(row["total_tax"]), 2),
            "unlinked_count": int(row["unlinked_count"] or 0),
        }
