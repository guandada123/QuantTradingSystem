"""模拟盘纸面成交（2026-12-20 用户授权）—— **仅 SIM_001，不触达实盘与券商**。

在 live_pipeline 生成信号报告并写信号/证据账本之后，若 `PAPER_TRADE_ENABLED` 为真：
  · 对报告中 `executable == True` 的 BUY/SELL 信号生成模拟盘（SIM_001）限价单；
  · BUY 股数由 Kelly+ATR 仓位模块（`shared.position_sizing.atr_kelly_position_size`）测算；
    情绪周期模块（`services.market_sentiment`）的 `regime_mult` 作为仓位上限乘数；
    策略生命周期模块（`services.strategy_lifecycle`）的 `retire` 状态禁止新开仓；
  · 通过 execution-service `POST /api/v1/orders/submit` 走数据库模拟成交（不调用 MiniQMT）；
  · 结果写 `paper_trades_<时间戳>.json` 并记日志。

硬边界（fail-closed）：
  · 账户常量 `SIM_001`，不可通过参数/环境变量改为其它账户；`REAL_001` 一律拒绝；
  · 不读写 Claw 实盘账本 `.workbuddy/data/user/portfolio.json`；不导入券商/下单原生客户端；
  · 默认关闭：仅 `PAPER_TRADE_ENABLED ∈ {1,true,yes,on}` 时执行；
  · 幂等：同一交易日 + 同一标的 + 同一方向最多一单（查当日 SIM_001 orders）；
  · T+1：当日新开仓不可卖（`opened_at` 日期 >= trade_date 的持仓跳过 SELL）；
  · 交易日/交易时段由 execution-service `order_validator` 兜底（非交易时段拒绝）。

数据口径与近似说明：
  · 市场宽度（advance/decline/涨停/跌停/炸板）取自 `daily_quote` 最近两个有数据的交易日收盘价；
    涨停/跌停/炸板按代码前缀近似阈值（300/301/688/689 → 19.5%，4/8/920 → 29.5%，其它 9.75%），
    不是全口径精确涨跌停统计；缺失 → 情绪模块 fail-closed（`regime_mult=0` → 当日不开新仓）。
  · 策略生命周期指标取自 `signal_outcomes`（当前为空 → `probation` → 不阻止开仓）；
  · Kelly 需要 win_rate/payoff_ratio；`signal_outcomes` 为空时不传（Kelly 权重 0 → 按风险预算/
    仓位上限测算）。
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

from services.indicators.volatility import calculate_atr
from services.market_sentiment import classify_sentiment
from services.strategy_lifecycle import evaluate_strategy_lifecycle
from shared.position_sizing import atr_kelly_position_size

logger = logging.getLogger(__name__)

PAPER_ACCOUNT_ID = "SIM_001"
PAPER_SOURCE = "PAPER"
PAPER_STRATEGY_NAME = "combo-vwm-bbr"
PAPER_TRADE_ENABLED_ENV = "PAPER_TRADE_ENABLED"
LOT_SIZE = 100
MAX_PAPER_POSITIONS = 3
COMMISSION_RATE = 0.0003
MIN_COMMISSION = 5.0
_TRUTHY = frozenset({"1", "true", "yes", "on"})
_ATR_MIN_BARS = 15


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


def compute_atr_value(history: Any) -> float | None:
    """从日线 bars（high/low/close）计算最后一根 ATR(14)；数据不足/非法返回 None。"""
    if not isinstance(history, list | tuple) or len(history) < _ATR_MIN_BARS:
        return None
    highs: list[float] = []
    lows: list[float] = []
    closes: list[float] = []
    for bar in history:
        if not isinstance(bar, Mapping):
            continue
        high = _as_float(bar.get("high"))
        low = _as_float(bar.get("low"))
        close = _as_float(bar.get("close"))
        if high is None or low is None or close is None:
            continue
        highs.append(high)
        lows.append(low)
        closes.append(close)
    if len(closes) < _ATR_MIN_BARS:
        return None
    series = calculate_atr(highs, lows, closes, period=14)
    if not series:
        return None
    value = _as_float(series[-1])
    if value is None or math.isnan(value) or value <= 0:
        return None
    return value


def _buy_commission(amount: float) -> float:
    return max(amount * COMMISSION_RATE, MIN_COMMISSION)


def size_buy_order(
    *,
    price: float,
    atr: float,
    equity: float,
    available_cash: float,
    regime_mult: float,
    win_rate: float | None = None,
    payoff_ratio: float | None = None,
) -> tuple[int, dict[str, Any]]:
    """Kelly+ATR 测股数 → 现金约束（含佣金）→ 整手向下取整；返回 (shares, sizing)。"""
    if price <= 0 or atr <= 0 or equity <= 0 or available_cash <= 0:
        return 0, {"reason": "invalid_input", "shares": 0}
    sizing = atr_kelly_position_size(
        price=price,
        atr=atr,
        equity=equity,
        win_rate=win_rate,
        payoff_ratio=payoff_ratio,
        regime_mult=regime_mult,
    )
    shares = _as_int(sizing.get("shares")) or 0
    shares = (shares // LOT_SIZE) * LOT_SIZE
    while shares >= LOT_SIZE:
        amount = price * shares
        if amount + _buy_commission(amount) <= available_cash:
            break
        shares -= LOT_SIZE
    if shares < LOT_SIZE:
        shares = 0
    return shares, sizing


def build_paper_plan(
    report: Mapping[str, Any],
    *,
    total_assets: float,
    available_cash: float,
    positions: list[Mapping[str, Any]] | None,
    orders_today: list[tuple[str, str]] | None,
    histories: Mapping[str, Any] | None,
    breadth: Mapping[str, Any] | None = None,
    lifecycle_status: str | None = None,
    max_positions: int = MAX_PAPER_POSITIONS,
    win_rate: float | None = None,
    payoff_ratio: float | None = None,
) -> dict[str, Any]:
    """纯计划函数（不触网/不写库）：生成模拟盘下单计划与跳过原因。"""
    trade_date = _report_trade_date(report)
    sentiment = classify_sentiment(dict(breadth) if isinstance(breadth, Mapping) else None)
    regime_mult = _as_float(sentiment.get("regime_mult")) or 0.0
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
    slots = max(0, int(max_positions) - len(held))
    retire_block = lifecycle_status == "retire"
    hist_map: Mapping[str, Any] = histories or {}

    orders: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []

    def _skip(ts_code: str, direction: str, reason: str, **extra: Any) -> None:
        skipped.append({"ts_code": ts_code, "direction": direction, "reason": reason, **extra})

    for entry in report.get("buy") or []:
        if not isinstance(entry, Mapping):
            continue
        ts_code = str(entry.get("ts_code") or "")
        if not ts_code:
            continue
        if entry.get("executable") is not True:
            _skip(ts_code, "BUY", "not_executable")
            continue
        realtime = entry.get("realtime")
        price = _as_float(realtime.get("current_price")) if isinstance(realtime, Mapping) else None
        if price is None or price <= 0:
            _skip(ts_code, "BUY", "price_missing")
            continue
        if ts_code in held:
            _skip(ts_code, "BUY", "already_held")
            continue
        if (ts_code, "BUY") in placed:
            _skip(ts_code, "BUY", "duplicate_order")
            continue
        if retire_block:
            _skip(ts_code, "BUY", "strategy_lifecycle_retire")
            continue
        if slots <= 0:
            _skip(ts_code, "BUY", "max_positions")
            continue
        atr = compute_atr_value(hist_map.get(ts_code))
        if atr is None:
            _skip(ts_code, "BUY", "atr_unavailable")
            continue
        shares, sizing = size_buy_order(
            price=price,
            atr=atr,
            equity=equity,
            available_cash=cash,
            regime_mult=regime_mult,
            win_rate=win_rate,
            payoff_ratio=payoff_ratio,
        )
        if shares < LOT_SIZE:
            _skip(ts_code, "BUY", "size_zero", sizing=sizing)
            continue
        amount = price * shares
        commission = _buy_commission(amount)
        cash -= amount + commission
        slots -= 1
        placed.add((ts_code, "BUY"))
        orders.append(
            {
                "ts_code": ts_code,
                "direction": "BUY",
                "quantity": shares,
                "price": round(price, 4),
                "strategy_name": PAPER_STRATEGY_NAME,
                "amount": round(amount, 2),
                "commission": round(commission, 2),
                "sizing": {
                    "shares": shares,
                    "weight": sizing.get("weight"),
                    "stop_price": sizing.get("stop_price"),
                    "planned_risk": sizing.get("planned_risk"),
                    "regime_mult": regime_mult,
                },
            }
        )

    for entry in report.get("sell") or []:
        if not isinstance(entry, Mapping):
            continue
        ts_code = str(entry.get("ts_code") or "")
        if not ts_code:
            continue
        if entry.get("executable") is not True:
            _skip(ts_code, "SELL", "not_executable")
            continue
        realtime = entry.get("realtime")
        price = _as_float(realtime.get("current_price")) if isinstance(realtime, Mapping) else None
        if price is None or price <= 0:
            _skip(ts_code, "SELL", "price_missing")
            continue
        pos = held.get(ts_code)
        if pos is None:
            _skip(ts_code, "SELL", "no_position")
            continue
        if (ts_code, "SELL") in placed:
            _skip(ts_code, "SELL", "duplicate_order")
            continue
        available_qty = _as_int(pos.get("available_quantity")) or 0
        if available_qty < LOT_SIZE:
            _skip(ts_code, "SELL", "available_quantity_insufficient")
            continue
        opened = _as_date(pos.get("opened_at"))
        if opened is None or opened >= trade_date:
            _skip(ts_code, "SELL", "t1_restricted")
            continue
        qty = (available_qty // LOT_SIZE) * LOT_SIZE
        placed.add((ts_code, "SELL"))
        orders.append(
            {
                "ts_code": ts_code,
                "direction": "SELL",
                "quantity": qty,
                "price": round(price, 4),
                "strategy_name": PAPER_STRATEGY_NAME,
                "amount": round(price * qty, 2),
                "commission": round(_buy_commission(price * qty), 2),
            }
        )

    return {
        "trade_date": trade_date.isoformat(),
        "sentiment": sentiment,
        "regime_mult": regime_mult,
        "lifecycle_status": lifecycle_status,
        "orders": orders,
        "skipped": skipped,
        "context": {
            "equity": equity,
            "available_cash_start": cash_start,
            "available_cash_end": round(max(cash, 0.0), 2),
            "held_count": len(held),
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
                "SELECT ts_code, total_quantity, available_quantity, opened_at FROM positions "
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
    """由 daily_quote 最近两个交易日收盘价近似计算市场宽度（见模块 docstring 口径说明）。"""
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
    histories: Mapping[str, Any] | None = None,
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
        histories=histories or {},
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
