"""模拟盘纸面成交（2026-12-20 授权「模拟盘成交」；2026-12-21 用户「模拟盘给最高授权操作不做限制」）——
**仅 SIM_001，不触达实盘与券商；不做风险/情绪/仓位限制**。

在 live_pipeline 生成信号报告并写信号/证据账本之后，若 `PAPER_TRADE_ENABLED` 为真：
  · 对报告中 BUY/SELL 信号（有正价格即可）生成模拟盘（SIM_001）限价单；
  · **不做限制**（2026-12-21）：不看情绪乘数、不看策略生命周期、不限单票仓位/持仓只数、
    不剔除 `executable=False`、不限制加仓——BUY 把当前可用现金在本次 BUY 候选间等分，
    每只按等分预算向下取 100 股整数手（含佣金），不足 1 手跳过；
  · 经 execution-service `POST /api/v1/orders/submit` 走数据库模拟成交（不调用 MiniQMT）；
  · 结果写 `paper_trades_<时间戳>.json` 并记日志；情绪/生命周期/广度仍计算并写入结果作参考。

硬边界（不变）：
  · 账户常量 `SIM_001`，不可通过参数/环境变量改为其它账户；`REAL_001` 一律拒绝；
  · 不读写 Claw 实盘账本 `.workbuddy/data/user/portfolio.json`；不导入券商/下单原生客户端；
  · 默认关闭：仅 `PAPER_TRADE_ENABLED ∈ {1,true,yes,on}` 时执行；
  · 保留的机械约束：每交易日 + 同一标的 + 同一方向最多一单（幂等）；A 股 100 股整手；
    T+1（`opened_at` 日期 >= trade_date 的持仓跳过 SELL）；
  · execution-service 对 SIM_001 免交易时段检查与风控前置（见 `order_manager/creation.py`、
    `api/orders.py`）；资金充足性仍由 `PositionManager.open_position` 兜底（不会透支）。
"""

from __future__ import annotations

import json
import logging
import math
import os
from collections.abc import Callable, Mapping
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import text

from services.market_sentiment import classify_sentiment
from services.strategy_lifecycle import evaluate_strategy_lifecycle

logger = logging.getLogger(__name__)

PAPER_ACCOUNT_ID = "SIM_001"
PAPER_SOURCE = "PAPER"
PAPER_STRATEGY_NAME = "combo-vwm-bbr"
PAPER_TRADE_ENABLED_ENV = "PAPER_TRADE_ENABLED"
LOT_SIZE = 100
COMMISSION_RATE = 0.0003
MIN_COMMISSION = 5.0
_TRUTHY = frozenset({"1", "true", "yes", "on"})


def is_paper_trading_enabled(env: Mapping[str, str] | None = None) -> bool:
    """`PAPER_TRADE_ENABLED` 为真值时启用；缺省/非法一律关闭（fail-closed）。"""
    source = os.environ if env is None else env
    raw = str(source.get(PAPER_TRADE_ENABLED_ENV, "") or "").strip().lower()
    return raw in _TRUTHY


def _as_float(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _as_int(value: Any) -> int | None:
    num = _as_float(value)
    if num is None or math.isnan(num):
        return None
    return int(num)


def _as_date(value: Any) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str) and value.strip():
        raw = value.strip()
        try:
            return date.fromisoformat(raw[:10])
        except ValueError:
            return None
    return None


def _report_trade_date(report: Mapping[str, Any], fallback: date | None = None) -> date:
    parsed = _as_date(report.get("trade_date"))
    return parsed or fallback or datetime.now().date()


def _buy_commission(amount: float) -> float:
    return max(amount * COMMISSION_RATE, MIN_COMMISSION)


def max_lots_with_budget(price: float, budget: float) -> int:
    """按预算（含佣金）最多可买多少手（100 股/手）；不足 1 手返回 0。"""
    if price <= 0 or budget <= 0:
        return 0
    lot_cost = price * LOT_SIZE
    lots = int(budget // lot_cost)
    while lots > 0:
        amount = lot_cost * lots
        if amount + _buy_commission(amount) <= budget:
            return lots
        lots -= 1
    return 0


def _entry_price(entry: Mapping[str, Any]) -> float | None:
    realtime = entry.get("realtime")
    price = _as_float(realtime.get("current_price")) if isinstance(realtime, Mapping) else None
    if price is None or price <= 0:
        return None
    return price


def build_paper_plan(
    report: Mapping[str, Any],
    *,
    total_assets: float,
    available_cash: float,
    positions: list[Mapping[str, Any]] | None = None,
    orders_today: list[tuple[str, str]] | None = None,
    breadth: Mapping[str, Any] | None = None,
    lifecycle_status: str | None = None,
) -> dict[str, Any]:
    """纯计划函数（不触网/不写库）：按「不做限制」规则生成模拟盘下单计划与跳过原因。

    2026-12-31 用户确认「入选 top5 等权调仓、卖出非入选旧持仓」：
      报告带 selection.selected 时进入调仓模式（目标等权，w = min(1/n, 50%)）——
      1) 卖：不在入选名单的持仓全部卖出（T+1 保护、整手）；
      2) 减：入选但持有超过等权目标的仓位，减到目标股数（T+1 保护）；
      3) 买：入选但低于目标的缺口按等权目标买入（现金 + 卖出预估回款；不够时等比缩放）；
      4) orders 顺序 = 卖单在前、买单在后。
      无 selection 的旧报告保持原有行为与顺序不变。
    """
    trade_date = _report_trade_date(report)
    sentiment = classify_sentiment(dict(breadth) if isinstance(breadth, Mapping) else None)
    equity = _as_float(total_assets) or 0.0
    cash = _as_float(available_cash) or 0.0
    cash_start = cash

    held: dict[str, Mapping[str, Any]] = {}
    for raw_pos in positions or []:
        if isinstance(raw_pos, Mapping) and raw_pos.get("ts_code"):
            held[str(raw_pos["ts_code"])] = raw_pos
    placed: set[tuple[str, str]] = set()
    for pair in orders_today or []:
        if isinstance(pair, tuple | list) and len(pair) == 2:
            placed.add((str(pair[0]), str(pair[1]).upper()))

    skipped: list[dict[str, Any]] = []
    buy_orders: list[dict[str, Any]] = []
    sell_orders: list[dict[str, Any]] = []

    def _skip(ts_code: str, direction: str, reason: str, **extra: Any) -> None:
        skipped.append({"ts_code": ts_code, "direction": direction, "reason": reason, **extra})

    selection = report.get("selection")
    selected_codes: list[str] = []
    if isinstance(selection, Mapping) and isinstance(selection.get("selected"), list):
        selected_codes = [str(c) for c in selection["selected"] if c]
    rebalance = bool(selected_codes)

    def _sell_reason_proceeds(amount: float) -> tuple[float, float]:
        commission = _buy_commission(amount)
        tax = amount * 0.0005  # 卖出印花税 0.05% 估算，最终以 execution-service 成交为准
        return commission, tax

    if rebalance:
        selected_set = set(selected_codes)
        # 选中标的与等权目标股数（w = min(1/n, 50%)）
        selected: list[tuple[str, float, Mapping[str, Any]]] = []
        for entry in report.get("buy") or []:
            if not isinstance(entry, Mapping):
                continue
            ts = str(entry.get("ts_code") or "")
            if not ts:
                continue
            if entry.get("selected") is False or ts not in selected_set:
                _skip(ts, "BUY", "not_selected")
                continue
            price = _entry_price(entry)
            if price is None:
                _skip(ts, "BUY", "price_missing")
                continue
            selected.append((ts, price, entry))
        n_sel = len(selected)
        weight = min(1.0 / n_sel, 0.5) if n_sel else 0.0
        target_amount = equity * weight
        targets: dict[str, int] = {
            ts: int(target_amount // (price * LOT_SIZE)) * LOT_SIZE for ts, price, _ in selected
        }
        sell_proceeds = 0.0

        # 1) 非入选持仓清仓
        for ts_code, pos in held.items():
            if ts_code in selected_set:
                continue
            qty_available = _as_int(pos.get("available_quantity")) or 0
            if qty_available < LOT_SIZE:
                _skip(ts_code, "SELL", "available_quantity_insufficient")
                continue
            opened = _as_date(pos.get("opened_at"))
            if opened is None or opened >= trade_date:
                _skip(ts_code, "SELL", "t1_restricted")
                continue
            if (ts_code, "SELL") in placed:
                _skip(ts_code, "SELL", "duplicate_order")
                continue
            price = _as_float(pos.get("current_price")) or _as_float(pos.get("cost_price")) or 0.0
            if price <= 0:
                _skip(ts_code, "SELL", "price_missing")
                continue
            qty = (qty_available // LOT_SIZE) * LOT_SIZE
            amount = price * qty
            commission, tax = _sell_reason_proceeds(amount)
            placed.add((ts_code, "SELL"))
            sell_proceeds += amount - commission - tax
            sell_orders.append(
                {
                    "ts_code": ts_code,
                    "direction": "SELL",
                    "quantity": qty,
                    "price": round(price, 4),
                    "strategy_name": PAPER_STRATEGY_NAME,
                    "amount": round(amount, 2),
                    "commission": round(commission, 2),
                    "signal_executable": True,
                    "reason": "rotation_out",
                }
            )

        # 2) 入选但超配：减仓到等权目标
        for ts_code, price, _entry in selected:
            cur_pos = held.get(ts_code)
            if not cur_pos:
                continue
            held_qty = _as_int(cur_pos.get("total_quantity")) or 0
            target_qty = targets.get(ts_code, 0)
            if held_qty <= target_qty:
                continue
            excess = ((held_qty - target_qty) // LOT_SIZE) * LOT_SIZE
            if excess < LOT_SIZE:
                continue
            if (ts_code, "SELL") in placed:
                _skip(ts_code, "SELL", "duplicate_order")
                continue
            available_qty = _as_int(cur_pos.get("available_quantity")) or 0
            qty = min(excess, (available_qty // LOT_SIZE) * LOT_SIZE)
            if qty < LOT_SIZE:
                _skip(ts_code, "SELL", "available_quantity_insufficient")
                continue
            opened = _as_date(cur_pos.get("opened_at"))
            if opened is None or opened >= trade_date:
                _skip(ts_code, "SELL", "t1_restricted")
                continue
            amount = price * qty
            commission, tax = _sell_reason_proceeds(amount)
            placed.add((ts_code, "SELL"))
            sell_proceeds += amount - commission - tax
            sell_orders.append(
                {
                    "ts_code": ts_code,
                    "direction": "SELL",
                    "quantity": qty,
                    "price": round(price, 4),
                    "strategy_name": PAPER_STRATEGY_NAME,
                    "amount": round(amount, 2),
                    "commission": round(commission, 2),
                    "signal_executable": True,
                    "reason": "trim_to_equal_weight",
                    "target_shares": target_qty,
                    "held_shares": held_qty,
                }
            )

        # 3) 买入缺口：target - held（等比缩放以不超可用资金）
        buy_plan: list[tuple[str, float, Mapping[str, Any], int]] = []
        for ts_code, price, entry in selected:
            if (ts_code, "BUY") in placed:
                _skip(ts_code, "BUY", "duplicate_order")
                continue
            held_qty = _as_int((held.get(ts_code) or {}).get("total_quantity")) or 0
            delta = max(0, targets.get(ts_code, 0) - held_qty)
            if delta < LOT_SIZE:
                continue
            buy_plan.append((ts_code, price, entry, delta))
        buying_power = cash + max(sell_proceeds, 0.0)
        total_cost = sum(
            price * qty * 1.0003 + (5.0 if price * qty <= 5.0 / 0.0003 else 0)
            for _, price, _, qty in buy_plan
        )
        scale = (
            1.0
            if total_cost <= buying_power or total_cost == 0
            else max(0.0, buying_power / total_cost)
        )
        for ts_code, price, entry, delta in buy_plan:
            qty = int(delta * scale // LOT_SIZE) * LOT_SIZE
            if qty < LOT_SIZE:
                _skip(ts_code, "BUY", "insufficient_cash", budget=round(target_amount, 2))
                continue
            amount = price * qty
            commission = _buy_commission(amount)
            if amount + commission > buying_power:
                _skip(ts_code, "BUY", "insufficient_cash", budget=round(target_amount, 2))
                continue
            buying_power -= amount + commission
            placed.add((ts_code, "BUY"))
            buy_orders.append(
                {
                    "ts_code": ts_code,
                    "direction": "BUY",
                    "quantity": qty,
                    "price": round(price, 4),
                    "strategy_name": PAPER_STRATEGY_NAME,
                    "amount": round(amount, 2),
                    "commission": round(commission, 2),
                    "signal_executable": entry.get("executable"),
                    "sizing": {
                        "target_amount": round(target_amount, 2),
                        "target_shares": targets.get(ts_code, 0),
                        "lots": qty // LOT_SIZE,
                    },
                }
            )
        budget = round(target_amount, 2) if n_sel else 0.0
        cash = buying_power
        orders = sell_orders + buy_orders
    else:
        # ───── 旧口径（无 selection）：买（现金等分）→ 卖（报告 sell 列表） ─────
        priced_buys: list[tuple[str, float, Mapping[str, Any]]] = []
        for entry in report.get("buy") or []:
            if not isinstance(entry, Mapping):
                continue
            ts_code = str(entry.get("ts_code") or "")
            if not ts_code:
                continue
            if entry.get("selected") is False:
                _skip(ts_code, "BUY", "not_selected")
                continue
            price = _entry_price(entry)
            if price is None:
                _skip(ts_code, "BUY", "price_missing")
                continue
            if (ts_code, "BUY") in placed:
                _skip(ts_code, "BUY", "duplicate_order")
                continue
            priced_buys.append((ts_code, price, entry))

        budget = (cash / len(priced_buys)) if priced_buys and cash > 0 else 0.0
        for ts_code, price, entry in priced_buys:
            lots = max_lots_with_budget(price, min(budget, cash))
            if lots < 1:
                _skip(ts_code, "BUY", "insufficient_cash", budget=round(budget, 2))
                continue
            shares = lots * LOT_SIZE
            amount = price * shares
            commission = _buy_commission(amount)
            cash -= amount + commission
            placed.add((ts_code, "BUY"))
            buy_orders.append(
                {
                    "ts_code": ts_code,
                    "direction": "BUY",
                    "quantity": shares,
                    "price": round(price, 4),
                    "strategy_name": PAPER_STRATEGY_NAME,
                    "amount": round(amount, 2),
                    "commission": round(commission, 2),
                    "signal_executable": entry.get("executable"),
                    "sizing": {"budget": round(budget, 2), "lots": lots},
                }
            )

        for entry in report.get("sell") or []:
            if not isinstance(entry, Mapping):
                continue
            ts_code = str(entry.get("ts_code") or "")
            if not ts_code:
                continue
            price = _entry_price(entry)
            if price is None:
                _skip(ts_code, "SELL", "price_missing")
                continue
            cur_pos = held.get(ts_code)
            if cur_pos is None:
                _skip(ts_code, "SELL", "no_position")
                continue
            if (ts_code, "SELL") in placed:
                _skip(ts_code, "SELL", "duplicate_order")
                continue
            available_qty = _as_int(cur_pos.get("available_quantity")) or 0
            if available_qty < LOT_SIZE:
                _skip(ts_code, "SELL", "available_quantity_insufficient")
                continue
            opened = _as_date(cur_pos.get("opened_at"))
            if opened is None or opened >= trade_date:
                _skip(ts_code, "SELL", "t1_restricted")
                continue
            qty = (available_qty // LOT_SIZE) * LOT_SIZE
            placed.add((ts_code, "SELL"))
            sell_orders.append(
                {
                    "ts_code": ts_code,
                    "direction": "SELL",
                    "quantity": qty,
                    "price": round(price, 4),
                    "strategy_name": PAPER_STRATEGY_NAME,
                    "amount": round(price * qty, 2),
                    "commission": round(_buy_commission(price * qty), 2),
                    "signal_executable": entry.get("executable"),
                }
            )
        orders = buy_orders + sell_orders
        sell_proceeds = 0.0

    return {
        "trade_date": trade_date.isoformat(),
        "unrestricted": True,
        "sentiment": sentiment,
        "lifecycle_status": lifecycle_status,
        "orders": orders,
        "skipped": skipped,
        "context": {
            "equity": equity,
            "available_cash_start": cash_start,
            "available_cash_end": round(max(cash, 0.0), 2),
            "held_count": len(held),
            "buy_candidates": len(selected) if rebalance else len(buy_orders),
            "per_buy_budget": round(budget, 2),
            "rebalance": rebalance,
            "sell_proceeds_estimate": round(sell_proceeds, 2) if rebalance else 0.0,
        },
    }


def _load_state(conn: Any, trade_date: date) -> dict[str, Any] | None:
    account = (
        conn.execute(
            text("SELECT total_assets, available_cash FROM accounts WHERE account_id = :aid"),
            {"aid": PAPER_ACCOUNT_ID},
        )
        .mappings()
        .fetchone()
    )
    if not account:
        return None
    positions = [
        dict(row)
        for row in conn.execute(
            text(
                "SELECT ts_code, total_quantity, available_quantity, opened_at, "
                "cost_price, current_price, market_value FROM positions "
                "WHERE account_id = :aid AND total_quantity > 0"
            ),
            {"aid": PAPER_ACCOUNT_ID},
        )
        .mappings()
        .fetchall()
    ]
    start = datetime.combine(trade_date, time.min)
    end = start + timedelta(days=1)
    orders_today = [
        (str(row["ts_code"]), str(row["direction"]))
        for row in conn.execute(
            text(
                "SELECT ts_code, direction FROM orders "
                "WHERE account_id = :aid AND created_at >= :start AND created_at < :end"
            ),
            {"aid": PAPER_ACCOUNT_ID, "start": start, "end": end},
        )
        .mappings()
        .fetchall()
    ]
    return {
        "total_assets": float(account["total_assets"] or 0),
        "available_cash": float(account["available_cash"] or 0),
        "positions": positions,
        "orders_today": orders_today,
    }


def _load_breadth(conn: Any) -> dict[str, Any] | None:
    """由 daily_quote 最近两个交易日收盘价近似计算市场宽度（仅作记录/参考，不参与限制）。"""
    rows = conn.execute(
        text("SELECT DISTINCT trade_date FROM daily_quote ORDER BY trade_date DESC LIMIT 2")
    ).fetchall()
    if len(rows) < 2:
        return None
    cur_date, prev_date = rows[0][0], rows[1][0]
    sql = text(
        """
        WITH cur AS (
            SELECT ts_code, close, high FROM daily_quote
            WHERE trade_date = :cur AND close IS NOT NULL
        ), prev AS (
            SELECT ts_code, close AS pre_close FROM daily_quote
            WHERE trade_date = :prev AND close IS NOT NULL AND close > 0
        ), j AS (
            SELECT c.ts_code, c.close, c.high, p.pre_close,
                   (c.close / p.pre_close) - 1 AS ret,
                   (c.high / p.pre_close) - 1 AS hret,
                   CASE
                       WHEN c.ts_code LIKE '300%' OR c.ts_code LIKE '301%'
                            OR c.ts_code LIKE '688%' OR c.ts_code LIKE '689%' THEN 0.195
                       WHEN substr(c.ts_code, 1, 1) IN ('4', '8')
                            OR c.ts_code LIKE '920%' THEN 0.295
                       ELSE 0.0975
                   END AS limit_ret
            FROM cur c JOIN prev p ON c.ts_code = p.ts_code
        )
        SELECT count(*) AS total,
               count(*) FILTER (WHERE ret > 0) AS advance_count,
               count(*) FILTER (WHERE ret < 0) AS decline_count,
               count(*) FILTER (WHERE ret >= limit_ret AND high >= close) AS limit_up_count,
               count(*) FILTER (WHERE ret <= -limit_ret) AS limit_down_count,
               count(*) FILTER (WHERE hret >= limit_ret AND ret < limit_ret)
                   AS broken_board_count
        FROM j
        """
    )
    row = conn.execute(sql, {"cur": cur_date, "prev": prev_date}).mappings().fetchone()
    if not row or not row["total"]:
        return None
    return {
        "advance_count": int(row["advance_count"] or 0),
        "decline_count": int(row["decline_count"] or 0),
        "limit_up_count": int(row["limit_up_count"] or 0),
        "limit_down_count": int(row["limit_down_count"] or 0),
        "broken_board_count": int(row["broken_board_count"] or 0),
        "basis": {
            "current_date": str(cur_date),
            "prev_date": str(prev_date),
            "total": int(row["total"]),
        },
    }


def _load_strategy_metrics(conn: Any, strategy_name: str) -> dict[str, Any] | None:
    row = (
        conn.execute(
            text(
                "SELECT count(*) AS n, avg(adjusted_return) AS avg_adjusted_return, "
                "avg(CASE WHEN is_win THEN 1.0 WHEN NOT is_win THEN 0.0 END) AS win_rate "
                "FROM signal_outcomes WHERE strategy_name = :s AND adjusted_return IS NOT NULL"
            ),
            {"s": strategy_name},
        )
        .mappings()
        .fetchone()
    )
    if not row or not row["n"]:
        return None
    avg_ret = _as_float(row["avg_adjusted_return"])
    win_rate = _as_float(row["win_rate"])
    if avg_ret is None or win_rate is None:
        return None
    return {
        "n": int(row["n"]),
        "avg_adjusted_return": avg_ret,
        "win_rate": win_rate,
        "max_drawdown": 0.0,
    }


def _order_success(resp: object) -> tuple[bool, str | None]:
    if not isinstance(resp, Mapping):
        return False, "invalid_response"
    if resp.get("success") is True:
        raw_data = resp.get("data")
        data = raw_data if isinstance(raw_data, Mapping) else {}
        status = str(data.get("status") or "").upper()
        if status in ("", "FILLED"):
            return True, None
        return False, f"status={status}"
    return False, str(resp.get("message") or resp.get("error") or "order_failed")


def _default_submit(payload: dict[str, Any]) -> dict[str, Any]:
    import asyncio

    from services.execution_client import execution_client

    return asyncio.run(execution_client.submit_order(**payload))


def run_paper_trading(
    report: Mapping[str, Any],
    *,
    engine: Any = None,
    output_dir: str | Path | None = None,
    submit: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """按信号报告执行一次模拟盘（SIM_001）纸面成交，返回结构化结果（不抛异常）。"""
    current = now or datetime.now()
    trade_date = _report_trade_date(report, fallback=current.date())
    result: dict[str, Any] = {
        "status": "ok",
        "unrestricted": True,
        "account_id": PAPER_ACCOUNT_ID,
        "trade_date": trade_date.isoformat(),
        "generated_at": current.isoformat(),
        "orders": [],
        "skipped": [],
        "counts": {"planned": 0, "filled": 0, "rejected": 0, "skipped": 0},
    }
    if engine is None:
        from models.database import engine as db_engine

        engine = db_engine
    try:
        with engine.connect() as conn:
            state = _load_state(conn, trade_date)
            breadth = _load_breadth(conn)
            metrics = _load_strategy_metrics(conn, PAPER_STRATEGY_NAME)
    except Exception as exc:  # noqa: BLE001
        result["status"] = "error"
        result["error"] = f"db_read_failed: {type(exc).__name__}"
        return result
    if state is None:
        result["status"] = "account_missing"
        return result

    lifecycle = evaluate_strategy_lifecycle(metrics, strategy_name=PAPER_STRATEGY_NAME)
    plan = build_paper_plan(
        report,
        total_assets=state["total_assets"],
        available_cash=state["available_cash"],
        positions=state["positions"],
        orders_today=state["orders_today"],
        breadth=breadth,
        lifecycle_status=str(lifecycle.get("status") or ""),
    )
    result["sentiment"] = plan["sentiment"]
    result["lifecycle"] = lifecycle
    result["skipped"] = plan["skipped"]
    result["context"] = plan["context"]

    submit_fn = submit or _default_submit
    for order in plan["orders"]:
        payload: dict[str, Any] = {
            "account_id": PAPER_ACCOUNT_ID,
            "ts_code": order["ts_code"],
            "direction": order["direction"],
            "order_type": "LIMIT",
            "price": order["price"],
            "quantity": order["quantity"],
            "strategy_name": order["strategy_name"],
            "source": PAPER_SOURCE,
        }
        try:
            resp: object = submit_fn(payload)
        except Exception as exc:  # noqa: BLE001
            resp = {"success": False, "error": f"submit_exception: {type(exc).__name__}"}
        ok, error = _order_success(resp)
        record = {**order, "ok": ok, "error": error}
        if isinstance(resp, Mapping):
            raw_data = resp.get("data")
            data = raw_data if isinstance(raw_data, Mapping) else {}
            record["order_id"] = data.get("order_id")
            raw_exec = data.get("execution")
            execution = raw_exec if isinstance(raw_exec, Mapping) else {}
            record["trade_id"] = execution.get("trade_id")
        result["orders"].append(record)

    result["counts"]["planned"] = len(plan["orders"])
    result["counts"]["filled"] = sum(1 for item in result["orders"] if item.get("ok"))
    result["counts"]["rejected"] = result["counts"]["planned"] - result["counts"]["filled"]
    result["counts"]["skipped"] = len(plan["skipped"])

    if output_dir is not None:
        try:
            out_dir = Path(output_dir)
            out_dir.mkdir(parents=True, exist_ok=True)
            path = out_dir / f"paper_trades_{current:%Y%m%d_%H%M%S}.json"
            path.write_text(
                json.dumps(result, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
            )
            result["summary_path"] = str(path)
        except OSError as exc:
            logger.warning("模拟盘成交结果写文件失败: %s", type(exc).__name__)
    return result
