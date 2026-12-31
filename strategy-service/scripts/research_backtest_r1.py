"""R1 全市场策略（combo-vwm-bbr BUY 前 5 等权）历史回测脚本（2026-12-31 入库版）。

背景：2026-12-31 的四轮回测（100 天 / 830 天 / 成本模型 / 可成交性）此前用容器内一次性
脚本执行、只有结果 JSON 留存（复核 O8：不可一键复现）。本脚本把它们合并为一个可重复运行
的实现（2023-07-03 ~ 2026-12-03 830 个信号日、4652 只、100,078 个 BUY 信号口径）。

口径（与方案第 21/22/25/26 节一致）：
  · 池：daily_quote 中历史 ≥260 根日线的沪深主板/中小板/创业板（前缀白名单，剔除科创/北交/ETF）
  · 信号：默认参数 vwm + bollinger → score = 0.6*VWM + 0.4*BBR（BBR 卖按 0.3 折）；score≥0.25 买入
  · 每日取 score 前 5 等权；信号日收盘买入；T+5 / T+20 收盘卖出
  · 三个口径同时输出：
      base         —— 毛收益（不设成交限制）
      cost         —— base 扣单笔成本（spread 5bp/边 + 佣金 0.25% 最低 5 元 + 卖出印花税 5bp
                      + 平方根冲击 1.0*日波动*sqrt(下单额/20日均成交额)，假定 equity/5 下单）
      tradability  —— 涨停附近/停牌不买（skip），跌停/停牌卖出顺延（最多 +5 日）后计毛收益
  · 仅输出策略侧日均收益与计数；沪深 300 基准对比由宿主侧（TUshare）并表（见
    workspace 回测 JSON / 方案文档），本脚本不联网。
  · 局限（读结论前必读）：未含 R2/R3（历史 StockInsight 与 LLM 不可回填）；当前股票池 → 幸存者
    偏差；全默认参数；未做显著性检验。

用法（容器内）：
  docker exec quant-strategy python3 /app/scripts/research_backtest_r1.py --out /tmp/bt_repro.json
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
import time
from pathlib import Path

_APP_DIR = Path(__file__).resolve().parent.parent
if str(_APP_DIR) not in sys.path:
    sys.path.insert(0, str(_APP_DIR))

from services.indicators import calculate_adx, calculate_rsi  # noqa: E402
from services.signals import generate_signals  # noqa: E402
from sqlalchemy import create_engine, text  # noqa: E402

PREFIXES = ("000", "001", "002", "003", "300", "301", "302", "600", "601", "603", "605")
SPREAD_BPS = 5.0
IMPACT_Y = 1.0
COMM_RATE = 0.00025
COMM_MIN = 5.0
STAMP = 0.0005


def _limit(code: str) -> float:
    c6 = code.split(".", maxsplit=1)[0]
    return 0.20 if c6.startswith(("300", "301", "302")) else 0.10


def _exit_return(h: list, closes: list[float], lim: float, n: int, j: int, k: int) -> float | None:
    """可成交性退出：卖出日跌停或停牌 → 顺延（最多 +5 日）；仍停牌返回 None。"""
    t = k
    roll = 0
    while t < n - 1 and roll < 5:
        if h[t][2] > 0 and (closes[t] / closes[t - 1] - 1) > -(lim - 0.003):
            break
        t += 1
        roll += 1
    if h[t][2] <= 0:
        return None
    return closes[t] / closes[j] - 1


def _compute_signals(hd: list, highs: list, lows: list, closes: list):
    """返回 (vwm, bollinger, adx, rsi) 序列；异常返回 None（该票跳过）。"""
    try:
        vs = generate_signals(hd, "vwm", {})
        bs = generate_signals(hd, "bollinger", {})
        adx = calculate_adx(highs, lows, closes, 14)[2]
        rsi = calculate_rsi(closes, 14)
        return vs, bs, adx, rsi
    except Exception:  # noqa: BLE001
        return None


def _trade_cost(adv_yuan: float, dvol: float, order: float) -> float:
    if order <= 0:
        return 0.0
    comm = max(COMM_RATE, COMM_MIN / order)
    spread = SPREAD_BPS / 10000.0
    ratio = order / adv_yuan if adv_yuan > 0 else 1.0
    impact = IMPACT_Y * max(dvol, 0.0) * math.sqrt(min(ratio, 1.0))
    return (comm + spread + impact) * 2 + STAMP  # 买+卖；卖出加印花税


def main() -> int:
    ap = argparse.ArgumentParser(
        description="R1 combo-vwm-bbr 前5等权 历史回测（base/cost/tradability）"
    )
    ap.add_argument("--start", default="2023-07-03")
    ap.add_argument("--end", default="2026-12-03")
    ap.add_argument("--equity", type=float, default=100000.0)
    ap.add_argument("--top-n", type=int, default=5)
    ap.add_argument("--out", default="/tmp/research_backtest_r1.json")
    args = ap.parse_args()

    eng = create_engine(os.environ["DATABASE_URL"])
    t0 = time.time()
    with eng.connect() as c:
        dates = [
            str(r[0])
            for r in c.execute(
                text("select distinct trade_date from daily_quote order by trade_date")
            )
        ]
        sig_dates = {d for d in dates if args.start <= d <= args.end}
        codes = [
            r[0]
            for r in c.execute(
                text("select ts_code from daily_quote group by ts_code having count(*)>=260")
            )
            if str(r[0]).startswith(PREFIXES)
        ]
        day: dict[str, list[dict]] = {}
        for code in codes:
            rows = c.execute(
                text(
                    "select trade_date,open,high,low,close,volume,amount from daily_quote "
                    "where ts_code=:c order by trade_date"
                ),
                {"c": code},
            ).fetchall()
            n = len(rows)
            if n < 140:
                continue
            h = [
                (str(r[0]), float(r[4]), float(r[5]), float(r[6]), float(r[2]), float(r[3]))
                for r in rows
            ]
            closes = [x[1] for x in h]
            highs = [x[4] for x in h]
            lows = [x[5] for x in h]
            hd = [
                {
                    "trade_date": x[0],
                    "open": x[1],
                    "high": x[4],
                    "low": x[5],
                    "close": x[1],
                    "vol": x[2],
                }
                for x in h
            ]
            computed = _compute_signals(hd, highs, lows, closes)
            if computed is None:
                continue
            vs, bs, adx, rsi = computed
            m = min(len(vs), len(bs), len(adx), len(rsi), n)
            lim = _limit(code)
            for j in range(60, min(m - 20, n)):
                d = h[j][0]
                if d not in sig_dates:
                    continue
                v = vs[j] or 0
                b = bs[j] or 0
                eff = b if b >= 0 else -abs(b) * 0.3
                score = 0.6 * v + 0.4 * eff
                if score < 0.25:
                    continue
                r5 = closes[j + 5] / closes[j] - 1
                r20 = closes[j + 20] / closes[j] - 1
                # 可成交性：信号日涨停附近/停牌 → 不可买
                tradable = h[j][2] > 0 and (closes[j] / closes[j - 1] - 1) < (lim - 0.003)

                r5t = _exit_return(h, closes, lim, n, j, j + 5) if tradable else None
                r20t = _exit_return(h, closes, lim, n, j, j + 20) if tradable else None
                # 可成交口径要求 T+5 与 T+20 都能成交退出（与方案第 26 节口径一致）
                tradable = tradable and r5t is not None and r20t is not None
                amts = [x[3] for x in h[max(0, j - 20) : j]]
                adv = sum(amts) / len(amts) * 1000.0 if amts else 0.0
                rets = [closes[k] / closes[k - 1] - 1 for k in range(max(1, j - 19), j + 1)]
                mu = sum(rets) / len(rets) if rets else 0.0
                dvol = (
                    math.sqrt(sum((x - mu) ** 2 for x in rets) / max(len(rets) - 1, 1))
                    if len(rets) > 2
                    else 0.0
                )
                cost = _trade_cost(adv, dvol, args.equity / args.top_n)
                day.setdefault(d, []).append(
                    {
                        "score": score,
                        "code": code,
                        "r5": r5,
                        "r20": r20,
                        "r5t": r5t,
                        "r20t": r20t,
                        "tradable": tradable,
                        "cost": cost,
                    }
                )

    def _avg(xs):
        xs = [x for x in xs if x is not None]
        return sum(xs) / len(xs) if xs else None

    out = {
        "window": [args.start, args.end],
        "universe": len(codes),
        "equity": args.equity,
        "days": {},
    }
    base5, base20, net5, net20, trad5, trad20 = [], [], [], [], [], []
    for d in sorted(day):
        recs = day[d]
        top = sorted(recs, key=lambda x: (-x["score"], x["code"]))[: args.top_n]
        b5, b20 = _avg([x["r5"] for x in top]), _avg([x["r20"] for x in top])
        c = _avg([x["cost"] for x in top]) or 0.0
        base5.append({"d": d, "v": b5, "n": len(top)})
        base20.append({"d": d, "v": b20, "n": len(top)})
        net5.append({"d": d, "v": b5 - c, "n": len(top)})
        net20.append({"d": d, "v": b20 - c, "n": len(top)})
        # tradability：先在 BUY 池剔除不可买（涨停附近/停牌）再取前 5（与方案第 26 节口径一致）
        pool_t = [x for x in recs if x["tradable"]]
        top_t = sorted(pool_t, key=lambda x: (-x["score"], x["code"]))[: args.top_n]
        if top_t:
            v5t = _avg([x["r5t"] for x in top_t])
            v20t = _avg([x["r20t"] for x in top_t])
            if v5t is not None:
                trad5.append({"d": d, "v": v5t, "n": len(top_t)})
            if v20t is not None:
                trad20.append({"d": d, "v": v20t, "n": len(top_t)})

    def _summary(rows):
        vals = [r["v"] for r in rows if r["v"] is not None]
        if not vals:
            return None
        return {
            "days": len(vals),
            "avg": round(sum(vals) / len(vals), 6),
            "win_rate": round(sum(1 for x in vals if x > 0) / len(vals), 4),
        }

    out["base"] = {"T+5": _summary(base5), "T+20": _summary(base20)}
    out["cost"] = {"T+5": _summary(net5), "T+20": _summary(net20)}
    out["tradability"] = {"T+5": _summary(trad5), "T+20": _summary(trad20)}
    out["signal_days"] = len(base5)
    out["elapsed_s"] = round(time.time() - t0, 1)
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
