"""
实盘数据管线 — 实时行情 + 策略信号生成

工作流:
  1. 读取 Claw 持仓 + 观察列表
  2. 获取实时行情（腾讯财经 API）
  3. 读取历史 K 线（Postgres daily_quote）
  4. 运行 VWM / BBR / COMBO 策略（个股优化参数）
  5. 合并信号输出 JSON

用法:
  python3 scripts/live_pipeline.py                          # 全市场选股（默认）
  python3 scripts/live_pipeline.py --universe auto          # 旧口径：Claw 持仓+观察+旧优化池
  python3 scripts/live_pipeline.py --output /tmp/signals.json
  python3 scripts/live_pipeline.py --stocks 600498.SH,002049.SZ  # 指定股票
"""

from __future__ import annotations

import argparse
import json
import logging
import math
import os
import sys
import urllib.request
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import TypeVar

_SCRIPT_SERVICE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_SCRIPT_SERVICE_DIR))
sys.path.insert(0, str(_SCRIPT_SERVICE_DIR.parent))

from services.indicators import calculate_adx, calculate_rsi
from services.param_grids import get_stock_params, get_stock_params_status
from services.signals import generate_signals
from sqlalchemy import create_engine, text

from shared.stock_symbol import normalize_ts_code, tencent_symbol

logging.basicConfig(level=logging.INFO, format="[%(asctime)s] %(message)s")
logger = logging.getLogger(__name__)

# ── 路径与数据库 ──
CLAW_SIM_DIR = Path("/tmp/claw_data")  # Claw simulation data mount point
_FALLBACK_SIM_DIR = Path(__file__).parent.parent / "shared" / "claw_data"
# 2026-10-19 修复：原先多写了一层 .parent → 指向 `/shared/claw_data`（根目录下，永不存在），
# 而文件其实在 `/app/shared/claw_data/`。
# __file__=/app/scripts/live_pipeline.py → parent=/app/scripts → parent.parent=/app ✓
# 后果（实测）：主路径 /tmp/claw_data 未挂载（compose 里没有该 volume）→ 走 fallback →
# fallback 路径错 → "Claw portfolio.json not found, using empty" → 股票列表 0 只 →
# 0 BUY / 0 SELL / 0 HOLD → Claw 侧选股顾问 candidates_found=0 → 模拟盘空仓近一个月。

# Claw 侧每交易日更新；阈值覆盖最长连续休市（7 天长假）
CLAW_SOURCE_MAX_BYTES = 512 * 1024  # 512 KiB 上限，防异常膨胀文件被整读
CLAW_SOURCE_MAX_AGE_SECONDS = 7 * 24 * 3600  # 超过 7 天未更新视为陈旧

_DATABASE_URL = os.environ.get(
    "DATABASE_URL",
    "postgresql+psycopg2://postgres:postgres@quant-postgres:5432/quantdb",
)
_ENGINE = None

# ── 腾讯实时行情 API ──
_TENCENT_QUOTE_URL = "https://qt.gtimg.cn/q={}"

# 策略配置
STRATEGIES = {
    "vwm": {"name": "VWM 动量", "weight": 0.6},
    "bollinger": {"name": "BBR 均值回归", "weight": 0.4},
    "combo-vwm-bbr": {"name": "COMBO 组合", "weight": 1.0},
}


def _valid_portfolio(value: object) -> bool:
    """Validate the small portfolio contract before consumers access it."""
    if not isinstance(value, dict) or not isinstance(value.get("positions"), dict):
        return False
    cash = value.get("cash", 0)
    if isinstance(cash, bool) or not isinstance(cash, int | float):
        return False
    if isinstance(cash, float) and not math.isfinite(cash):
        return False
    if not isinstance(value.get("config", {}), dict):
        return False
    return all(
        bool(code.strip()) and isinstance(info, dict) and isinstance(info.get("name", ""), str)
        for code, info in value["positions"].items()
    )


def _valid_watchlist(value: object) -> bool:
    if not isinstance(value, list):
        return False
    return all(
        isinstance(item, dict)
        and isinstance(item.get("code"), str)
        and bool(item["code"].strip())
        and isinstance(item.get("name", ""), str)
        for item in value
    )


_Payload = TypeVar("_Payload", dict, list)


def _try_load(path: Path) -> tuple[object | None, str | None, float | None]:
    """Bound the read even if the file grows; sample mtime on that same inode."""
    try:
        with path.open("rb") as stream:
            raw = stream.read(CLAW_SOURCE_MAX_BYTES + 1)
            if len(raw) > CLAW_SOURCE_MAX_BYTES:
                return None, "too_large", None
            try:
                mtime = os.fstat(stream.fileno()).st_mtime
            except OSError:
                mtime = None  # Bytes are still usable, but their age is unknown.
        value = json.loads(raw.decode("utf-8"))
    except FileNotFoundError:
        return None, "missing", None
    except UnicodeDecodeError:
        return None, "decode_error", None
    except OSError as exc:
        return None, f"unreadable:{type(exc).__name__}", None
    except (ValueError, RecursionError):
        return None, "invalid_json", None
    return value, None, mtime


def _source_freshness(mtime: float | None) -> tuple[str, int | None]:
    """Use the unrounded delta for both future and staleness boundaries."""
    if mtime is None:
        return "unknown", None
    age = datetime.now().timestamp() - mtime
    if age < 0:
        return "unknown", None
    return ("fresh" if age <= CLAW_SOURCE_MAX_AGE_SECONDS else "stale"), int(age)


def _parse_quote_source_time(raw: object) -> str | None:
    """腾讯行情 fields[30] 是源时间戳（交易所本地时间 YYYYMMDDHHMMSS）；缺失或非法返回 None。"""
    if not isinstance(raw, str):
        return None
    text = raw.strip()
    if len(text) < 14 or not text[:14].isdigit():
        return None
    try:
        return datetime.strptime(text[:14], "%Y%m%d%H%M%S").isoformat()
    except ValueError:
        return None


def _read_claw_source(
    filename: str, validator: Callable[[object], bool], empty_value: _Payload
) -> tuple[_Payload, dict]:
    """Read primary then fallback and retain diagnostics without raising."""
    errors = {}
    for label, base in (("primary", CLAW_SIM_DIR), ("fallback", _FALLBACK_SIM_DIR)):
        path = base / filename
        value, reason, mtime = _try_load(path)
        if reason is None:
            if validator(value):
                is_empty = not (value["positions"] if isinstance(value, dict) else value)
                status = "empty" if is_empty else ("healthy" if label == "primary" else "fallback")
                reason = (
                    "primary_valid"
                    if label == "primary"
                    else errors.get("primary", "primary_unavailable")
                )
                freshness, age = _source_freshness(mtime)
                return value, {
                    "status": status,
                    "source": label,
                    "empty": is_empty,
                    "errors": errors,
                    "reason": reason,
                    "freshness": freshness,
                    "age_seconds": age,
                }
            reason = "invalid_schema"
        errors[label] = reason
        logger.warning("Claw %s %s: %s", filename, label, reason)

    return empty_value, {
        "status": "unavailable",
        "source": None,
        "empty": None,
        "errors": errors,
        "reason": ";".join(f"{key}:{value}" for key, value in errors.items()),
        "freshness": "unknown",
        "age_seconds": None,
    }


def read_claw_snapshot(*, read_watchlist: bool = True) -> dict:
    """Read Claw inputs once for a consistent pipeline cycle."""
    portfolio, portfolio_status = _read_claw_source(
        "portfolio.json", _valid_portfolio, {"positions": {}, "cash": 0, "config": {}}
    )
    if read_watchlist:
        watchlist, watchlist_status = _read_claw_source("watchlist.json", _valid_watchlist, [])
    else:
        watchlist, watchlist_status = (
            [],
            {
                "status": "not_read",
                "source": None,
                "empty": None,
                "errors": {},
                "reason": "manual_stocks",
                "freshness": "unknown",
                "age_seconds": None,
            },
        )
    return {
        "portfolio": portfolio,
        "watchlist": watchlist,
        "sources": {"portfolio": portfolio_status, "watchlist": watchlist_status},
    }


def get_engine():
    global _ENGINE
    if _ENGINE is None:
        _ENGINE = create_engine(_DATABASE_URL)
    return _ENGINE


# ============================================================
# 1. 读取 Claw 数据
# ============================================================


def read_claw_portfolio() -> dict:
    """读取 Claw 模拟盘持仓，保留历史 dict 返回契约。"""
    value, _ = _read_claw_source(
        "portfolio.json", _valid_portfolio, {"positions": {}, "cash": 0, "config": {}}
    )
    return value


def read_claw_watchlist() -> list:
    """读取 Claw 观察列表，保留历史 list 返回契约。"""
    value, _ = _read_claw_source("watchlist.json", _valid_watchlist, [])
    return value


def build_stock_list(snapshot: dict | None = None) -> list[dict]:
    """构建统一股票列表（持仓 + 观察列表）；可复用同一周期快照。"""
    snapshot = snapshot or read_claw_snapshot()
    portfolio = snapshot["portfolio"]
    watchlist = snapshot["watchlist"]

    seen = set()
    stocks = []

    # 持仓股（优先）
    for code, info in portfolio.get("positions", {}).items():
        ts_code = normalize_ts_code(code)
        if ts_code not in seen:
            seen.add(ts_code)
            stocks.append({"ts_code": ts_code, "name": info.get("name", ""), "source": "portfolio"})

    # 观察列表
    for s in watchlist:
        code = s["code"]
        ts_code = normalize_ts_code(code)
        if ts_code not in seen:
            seen.add(ts_code)
            stocks.append({"ts_code": ts_code, "name": s.get("name", ""), "source": "watchlist"})

    return stocks


# ============================================================
# 1b. 全市场选股（2026-12-31）
# ============================================================
# 背景：候选池原本 = Claw 模拟盘持仓 + 观察列表，不足 5 只时从旧参数池
# （stock_vwm_params.json，22 只）按代码字典序补 15 只 → 长期只有 ~16 只。
# 全市场模式改为：daily_quote 里近 180 个交易日有 ≥60 根日线的全部 A 股，
# 剔除科创（688/689）、北交（4/8/92 开头）、ETF/基金等非股票代码（按前缀白名单），
# 名称来自实时行情，剔除 ST / 退市。信号仍为 combo-vwm-bbr；BUY 按 combo_score
# 降序取前 SELECT_TOP_N 只作为本轮「选股」（report.buy[*].selected）。
FULL_MARKET_SOURCE = "all_market"
FULL_MARKET_MIN_BARS = 60
FULL_MARKET_WINDOW_DAYS = 180
# 沪深主板 + 中小板 + 创业板（含 302）；科创 688/689 与北交 4/8/92 不在白名单
FULL_MARKET_STOCK_PREFIXES = (
    "000",
    "001",
    "002",
    "003",
    "300",
    "301",
    "302",
    "600",
    "601",
    "603",
    "605",
)
SELECT_TOP_N = 5


def is_full_market_stock_code(ts_code: str) -> bool:
    """是否纳入全市场股票池（按代码前缀白名单；科创/北交/ETF 一律 False）。"""
    return str(ts_code or "").startswith(FULL_MARKET_STOCK_PREFIXES)


def is_risk_name(name: str) -> bool:
    """ST / *ST / 退市整理期股票（名称来自行情简称）。"""
    text = str(name or "").upper()
    return "ST" in text or "退" in text


def _combo_score(sig_data: dict) -> float:
    """combo-vwm-bbr 默认权重下的得分：0.6*VWM + 0.4*BBR（BBR 卖出按 0.3 打折）。

    BUY 档位：VWM1+BBR1=1.0 > VWM1+BBR0=0.6 > VWM1+BBR-1=0.48 > VWM0+BBR1=0.4。
    """
    vwm = int((sig_data.get("vwm") or {}).get("signal", 0) or 0)
    bbr = int((sig_data.get("bbr") or {}).get("signal", 0) or 0)
    effective_bbr = bbr if bbr >= 0 else -abs(bbr) * 0.3
    return round(0.6 * vwm + 0.4 * effective_bbr, 4)


def build_full_market_stock_list() -> list[dict]:
    """全市场股票池：daily_quote 近 180 个交易日 ≥60 根日线的 A 股（已按前缀过滤）。"""
    engine = get_engine()
    query = text(
        """
        SELECT ts_code
        FROM daily_quote
        WHERE trade_date >= :cutoff
        GROUP BY ts_code
        HAVING COUNT(*) >= :min_bars
        """
    )
    with engine.connect() as conn:
        latest = conn.execute(text("SELECT max(trade_date) FROM daily_quote")).scalar()
        if latest is None:
            return []
        cutoff = date.fromisoformat(str(latest)[:10]) - timedelta(days=FULL_MARKET_WINDOW_DAYS)
        rows = conn.execute(query, {"cutoff": cutoff, "min_bars": FULL_MARKET_MIN_BARS}).fetchall()
    codes = [r[0] for r in rows]
    stocks = []
    for code in sorted(set(codes)):
        if not is_full_market_stock_code(code):
            continue
        stocks.append({"ts_code": code, "name": code, "source": FULL_MARKET_SOURCE})
    return stocks


# ============================================================
# 2. 实时行情获取
# ============================================================


_QUOTE_BATCH_SIZE = 100
_QUOTE_FETCH_WORKERS = 6


def _parse_quote_text(raw: str, code_map: dict[str, str], out: dict) -> None:
    """解析腾讯行情文本行，写入 out（键为 ts_code）。"""
    for line in raw.strip().split("\n"):
        line = line.strip()
        if not line or '="' not in line:
            continue
        try:
            content = line.split('="', 1)[1]
            if content.endswith('";'):
                content = content[:-2]
            fields = content.split("~")
            if len(fields) < 40:
                continue
            # 行格式为 v_sh600519="1~贵州茅台~..."; fields[0] 是类型标志("1")，不是 symbol。
            # symbol 在赋值前缀 v_<market><code> 里（与 code_map 的 key 一致）。
            prefix = line.split("=", 1)[0].strip()
            sym = prefix[2:].lower() if prefix.startswith("v_") else prefix.lower()
            ts_code = code_map.get(sym)
            if not ts_code:
                logger.debug("实时行情符号未匹配，跳过: %s", sym)
                continue
            out[ts_code] = {
                "name": fields[1],
                "current_price": float(fields[3]) if fields[3] else 0,
                "prev_close": float(fields[4]) if fields[4] else 0,
                "open": float(fields[5]) if fields[5] else 0,
                "volume": int(fields[6]) if fields[6] else 0,
                "bid": float(fields[9]) if fields[9] else 0,
                "ask": float(fields[10]) if fields[10] else 0,
                "high": float(fields[33]) if fields[33] else 0,
                "low": float(fields[34]) if fields[34] else 0,
                "change_pct": float(fields[32]) if fields[32] else 0,
                "amount": float(fields[37]) if fields[37] else 0,
                "timestamp": datetime.now().isoformat(),
                # 源时间戳（供应商 quoted time），与上面本地抓取时刻区分开
                "source_timestamp": _parse_quote_source_time(fields[30]),
            }
        except (IndexError, ValueError) as e:
            logger.debug("批量行情行解析失败，跳过: %s", e)
            continue


def _fetch_quote_batch(batch: list[str], code_map: dict[str, str]) -> dict:
    out: dict = {}
    url = _TENCENT_QUOTE_URL.format(",".join(batch))
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=15) as resp:
            raw = resp.read().decode("gbk", errors="ignore")
        _parse_quote_text(raw, code_map, out)
    except Exception as e:  # noqa: BLE001
        logger.warning("批量行情获取失败: %s", e)
    return out


def fetch_realtime_quotes(stocks: list[dict]) -> dict:
    """批量获取实时行情（腾讯财经 qt.gtimg.cn）。

    2026-12-31 全市场选股：单批 30→100、多批 6 线程并发。
    4700+ 只串行 ~120s → 并发 ~15s；sim_signal_advisor 调管线超时 60s，必须压住。
    """
    symbols = []
    code_map = {}
    for s in stocks:
        ts = s["ts_code"]
        symbol = tencent_symbol(ts)
        symbols.append(symbol)
        code_map[symbol] = ts

    batches = [
        symbols[i : i + _QUOTE_BATCH_SIZE] for i in range(0, len(symbols), _QUOTE_BATCH_SIZE)
    ]
    results: dict = {}
    if len(batches) <= 1:
        for batch in batches:
            results.update(_fetch_quote_batch(batch, code_map))
        return results
    with ThreadPoolExecutor(max_workers=_QUOTE_FETCH_WORKERS) as pool:
        futures = [pool.submit(_fetch_quote_batch, batch, code_map) for batch in batches]
        for fut in futures:
            results.update(fut.result())
    return results


# ============================================================
# 3. 数据库查询历史数据
# ============================================================


def fetch_history(ts_code: str) -> list[dict]:
    """从 daily_quote 获取近 100 个交易日 K 线

    2026-10-19 修复（实测 daily_quote 里 ts_code 的格式是 `600036.SH`）：
      原 SQL 是 `WHERE ts_code = :code AND ts_code LIKE :suffix`，而 :code 传的是
      **去掉后缀的纯代码** `600036`、:suffix 传 `%.SH` —— 两个条件互相矛盾
      （一个要求不带后缀、一个要求带后缀），实测 `ts_code = '600036'` 命中 **0 行**。
      结果：每只票都返回「无历史数据」→ 全部降级为 HOLD，信号体系形同停摆。
      改为直接用完整 ts_code 精确匹配。
    """
    engine = get_engine()
    query = text("""
        SELECT trade_date, open, high, low, close, volume, amount
        FROM daily_quote
        WHERE ts_code = :full
        ORDER BY trade_date DESC
        LIMIT 120
    """)
    with engine.connect() as conn:
        rows = conn.execute(query, {"full": ts_code}).fetchall()
    result = []
    for r in reversed(rows):
        result.append(
            {
                "trade_date": str(r[0]),
                "open": float(r[1]),
                "high": float(r[2]),
                "low": float(r[3]),
                "close": float(r[4]),
                "vol": int(r[5]),
                "amount": float(r[6]),
            }
        )
    return result


# ============================================================
# 4. 策略信号生成
# ============================================================


def compute_signals(ts_code: str, history: list[dict], realtime: dict) -> dict:
    """对单只股票运行所有策略"""
    if not history:
        return {"error": "无历史数据"}

    # 将实时行情追加到历史数据末尾作为最新 K 线
    if realtime and realtime.get("current_price", 0) > 0:
        today_str = date.today().isoformat()
        last_row = history[-1]
        if last_row["trade_date"] != today_str:
            merged = history + [
                {
                    "trade_date": today_str,
                    "close": realtime["current_price"],
                    "high": max(realtime["high"], realtime["current_price"]),
                    "low": min(realtime["low"], realtime["current_price"])
                    if realtime["low"] > 0
                    else realtime["current_price"],
                    "vol": realtime.get("volume", 0),
                    "amount": realtime.get("amount", 0),
                }
            ]
        else:
            merged = history
            merged[-1]["close"] = realtime["current_price"]
            merged[-1]["vol"] = realtime.get("volume", merged[-1].get("vol", 0))
    else:
        merged = history

    if len(merged) < 60:
        return {"error": f"数据不足 ({len(merged)}天)"}

    results = {}
    # VWM
    vwm_p = get_stock_params(ts_code, "vwm") or {}
    vwm_sig = generate_signals(merged, "vwm", vwm_p)
    results["vwm"] = {
        "signal": int(vwm_sig[-1]) if vwm_sig else 0,
        "latest_buy": sum(1 for s in vwm_sig[-10:] if s == 1) if vwm_sig else 0,
        "latest_sell": sum(1 for s in vwm_sig[-10:] if s == -1) if vwm_sig else 0,
    }

    # BBR
    bbr_p = get_stock_params(ts_code, "bollinger") or {}
    bbr_sig = generate_signals(merged, "bollinger", bbr_p)
    results["bbr"] = {
        "signal": int(bbr_sig[-1]) if bbr_sig else 0,
        "latest_buy": sum(1 for s in bbr_sig[-10:] if s == 1) if bbr_sig else 0,
        "latest_sell": sum(1 for s in bbr_sig[-10:] if s == -1) if bbr_sig else 0,
    }

    # COMBO
    combo_p = {"vwm_params": vwm_p, "bbr_params": bbr_p}
    combo_sig = generate_signals(merged, "combo-vwm-bbr", combo_p)
    results["combo"] = {
        "signal": int(combo_sig[-1]) if combo_sig else 0,
        "latest_buy": sum(1 for s in combo_sig[-10:] if s == 1) if combo_sig else 0,
        "latest_sell": sum(1 for s in combo_sig[-10:] if s == -1) if combo_sig else 0,
    }

    # 指标快照（2026-12-31）：R3 规则与投顾 ADX/RSI 过滤需要数值（此前报告只有方向没有读数）。
    _closes = [float(d["close"]) for d in merged]
    _highs = [float(d.get("high", d["close"]) or d["close"]) for d in merged]
    _lows = [float(d.get("low", d["close"]) or d["close"]) for d in merged]
    try:
        _rsi = calculate_rsi(_closes, 14)
        _adx = calculate_adx(_highs, _lows, _closes, 14)[2]
        _rsi_v = float(_rsi[-1]) if _rsi else float("nan")
        _adx_v = float(_adx[-1]) if _adx else float("nan")
    except Exception:  # noqa: BLE001
        _rsi_v = float("nan")
        _adx_v = float("nan")
    results["indicators"] = {
        "rsi": None if math.isnan(_rsi_v) else round(_rsi_v, 2),
        "adx": None if math.isnan(_adx_v) else round(_adx_v, 2),
    }

    return results


# ============================================================
# 5. 信号汇总 + 输出
# ============================================================


def signal_to_action(sig: int) -> str:
    return {1: "BUY", -1: "SELL", 0: "HOLD"}.get(sig, "HOLD")


def _has_live_quote(realtime: object) -> bool:
    """可用实时行情必须带正现价；空 dict / 0 / 非数值一律不算。"""
    if not isinstance(realtime, dict) or not realtime:
        return False
    price = realtime.get("current_price")
    if isinstance(price, bool):
        return False
    try:
        return float(price) > 0
    except (TypeError, ValueError):
        return False


def _quote_source_time(realtime: object) -> str | None:
    """取供应商源时间戳（ISO）；没有或不可解析返回 None。"""
    if not isinstance(realtime, dict):
        return None
    raw = realtime.get("source_timestamp")
    if not isinstance(raw, str) or not raw:
        return None
    try:
        datetime.fromisoformat(raw)
    except ValueError:
        return None
    return raw


def _classify_signal(
    realtime: object, source: str, snapshot: dict
) -> tuple[str, bool, list[str], str | None]:
    """fail-closed 标注：空 realtime → invalid；源陈旧或缺供应商时间戳 → 不可执行。"""
    reasons: list[str] = []
    live = _has_live_quote(realtime)
    if not live:
        reasons.append("realtime_missing")
    as_of = _quote_source_time(realtime) if live else None
    if live and as_of is None:
        reasons.append("source_timestamp_missing")
    sources = snapshot.get("sources")
    source_status = sources.get(source) if isinstance(sources, dict) else None
    if isinstance(source_status, dict) and source_status.get("freshness") == "stale":
        reasons.append("source_stale")
    signal_status = "valid" if live else "invalid"
    return signal_status, not reasons, reasons, as_of


def _stale_sources(stocks: list[dict], snapshot: dict) -> list[str]:
    sources = snapshot.get("sources")
    if not isinstance(sources, dict):
        return []
    stale = []
    for source in sorted({s.get("source", "") for s in stocks}):
        status = sources.get(source)
        if isinstance(status, dict) and status.get("freshness") == "stale":
            stale.append(source)
    return stale


def _latest_source_time(quote_map: dict, codes: list[str]) -> str | None:
    latest: datetime | None = None
    for ts in codes:
        raw = _quote_source_time(quote_map.get(ts))
        if raw is None:
            continue
        parsed = datetime.fromisoformat(raw)
        if parsed.tzinfo is not None:
            parsed = parsed.replace(tzinfo=None)
        if latest is None or parsed > latest:
            latest = parsed
    return latest.isoformat() if latest is not None else None


def generate_report(
    stocks: list[dict],
    signals: dict,
    snapshot: dict | None = None,
    quotes: dict | None = None,
    *,
    universe: str = "auto",
    top_n: int = SELECT_TOP_N,
) -> dict:
    """生成结构化信号报告，现金与标的使用同一份输入快照。

    2026-12-18（A4）：保留既有键名与退出码契约，只增字段——每条信号补
    signal_status / executable / invalid_reasons / as_of，报告级标出
    realtime_status / realtime_missing_codes / warnings / as_of 与覆盖率统计。
    """
    if snapshot is None:
        snapshot = read_claw_snapshot()
    buy_signals = []
    sell_signals = []
    entries: list[dict] = []
    valid_count = 0
    total_cash = snapshot["portfolio"].get("cash", 0)

    def _valid_signal(ts_code: str) -> dict | None:
        """仅「无 error 且带 combo 段」的信号视为有效；无历史/数据不足计入 no_data。"""
        sig_data = signals.get(ts_code)
        if not isinstance(sig_data, dict) or "error" in sig_data or "combo" not in sig_data:
            return None
        return sig_data

    for s in stocks:
        ts = s["ts_code"]
        sig_data = _valid_signal(ts)
        if sig_data is None:
            continue
        valid_count += 1

        combo = sig_data.get("combo", {})
        action = signal_to_action(combo.get("signal", 0))
        realtime = sig_data.get("realtime", {})
        if not isinstance(realtime, dict):
            realtime = {}
        signal_status, executable, reasons, as_of = _classify_signal(
            realtime, s.get("source", ""), snapshot
        )
        entry = {
            "ts_code": ts,
            "name": s["name"],
            "source": s["source"],
            "combo_signal": action,
            "combo_confidence": abs(combo.get("signal", 0)),
            "combo_score": _combo_score(sig_data),
            # 平铺字段（2026-12-31）：投顾脚本 sim_signal_advisor 读 s["adx"]/s["rsi"]/s["current_price"]，
            # 此前报告只有嵌套结构 → ADX 默认 0 把所有 BUY 拦光。平铺后旧读取端不改也能用。
            "adx": (sig_data.get("indicators") or {}).get("adx"),
            "rsi": (sig_data.get("indicators") or {}).get("rsi"),
            "current_price": realtime.get("current_price"),
            "current_price_change": realtime.get("change_pct"),
            "vwm": sig_data.get("vwm", {}),
            "bbr": sig_data.get("bbr", {}),
            "realtime": realtime,
            "signal_status": signal_status,
            "executable": executable,
            "invalid_reasons": reasons,
            "as_of": as_of,
        }
        entries.append(entry)

        if action == "BUY":
            buy_signals.append(entry)
        elif action == "SELL":
            sell_signals.append(entry)

    # 全市场选股：BUY 按（可执行优先 → combo_score 降序 → 代码升序）排名，前 top_n 只标 selected
    selection: dict | None = None
    if universe == "all":
        ranked = sorted(
            buy_signals,
            key=lambda e: (0 if e["executable"] else 1, -e["combo_score"], e["ts_code"]),
        )
        for rank, entry in enumerate(ranked, 1):
            entry["rank"] = rank
            entry["selected"] = bool(entry["executable"] and rank <= top_n)
        buy_signals = ranked
        selection = {
            "universe": "all",
            "top_n": top_n,
            "selected": [e["ts_code"] for e in ranked if e["selected"]],
        }

    # 覆盖率只按本次请求的代码集合计（与报价字典取交集，忽略多出来的代码）
    requested = {s["ts_code"] for s in stocks}
    if quotes is None:
        quote_map = {
            code: sig.get("realtime")
            for code, sig in signals.items()
            if isinstance(sig, dict) and isinstance(sig.get("realtime"), dict)
        }
    else:
        quote_map = quotes if isinstance(quotes, dict) else {}
    covered_codes = sorted(code for code in requested if _has_live_quote(quote_map.get(code)))
    missing_codes = sorted(requested - set(covered_codes))
    total = len(requested)
    covered = len(covered_codes)
    if total == 0:
        realtime_status = "unknown"
    elif covered == 0:
        realtime_status = "missing"
    elif covered == total:
        realtime_status = "ok"
    else:
        realtime_status = "partial"

    executable_count = sum(1 for e in entries if e["executable"])
    invalid_count = sum(1 for e in entries if e["signal_status"] == "invalid")
    warnings: list[str] = []
    if missing_codes:
        preview = ",".join(missing_codes[:5]) + ("..." if len(missing_codes) > 5 else "")
        warnings.append(
            f"实时行情缺失：覆盖 {covered}/{total} 只（缺 {preview}），"
            "缺失标的信号标为 invalid/不可执行"
        )
    for source in _stale_sources(stocks, snapshot):
        status = (snapshot.get("sources") or {}).get(source) or {}
        warnings.append(
            f"上游数据源陈旧：{source} freshness=stale（age_seconds={status.get('age_seconds')}），"
            "该来源信号标为不可执行"
        )
    params_status = get_stock_params_status()
    if params_status.get("status") != "verified":
        warnings.append(
            "个股最优参数 stock_vwm_params/stock_bbr_params 状态为 "
            f"{params_status.get('status')}（旧口径网格搜索，来源/窗口未记录），"
            "当前仅作参考、尚未复核"
        )

    report = {
        "claw_sources": snapshot["sources"],
        "generated_at": datetime.now().isoformat(),
        "as_of": _latest_source_time(quote_map, covered_codes),
        "trade_date": date.today().isoformat(),
        "market_status": "open" if 9 <= datetime.now().hour < 15 else "closed",
        "realtime_status": realtime_status,
        "realtime_missing_codes": missing_codes,
        "warnings": warnings,
        "summary": {
            "total_stocks": len(stocks),
            "valid_signals": valid_count,
            "no_data_signals": len(stocks) - valid_count,
            "buy_signals": len(buy_signals),
            "sell_signals": len(sell_signals),
            "hold_signals": valid_count - len(buy_signals) - len(sell_signals),
            "portfolio_value": total_cash,
            "realtime_quotes": covered,
            "realtime_missing": len(missing_codes),
            "realtime_coverage": round(covered / total, 4) if total else 0.0,
            "executable_signals": executable_count,
            "unexecutable_signals": valid_count - executable_count,
            "invalid_signals": invalid_count,
        },
        "buy": buy_signals,
        "sell": sell_signals,
        "all": [
            {
                "ts_code": e["ts_code"],
                "name": e["name"],
                "signal": e["combo_signal"],
                "signal_status": e["signal_status"],
                "executable": e["executable"],
                "as_of": e["as_of"],
            }
            for e in entries
        ],
        "watchlist_only": [
            {
                "ts_code": e["ts_code"],
                "name": e["name"],
                "signal": e["combo_signal"],
                "signal_status": e["signal_status"],
                "executable": e["executable"],
                "as_of": e["as_of"],
            }
            for e in entries
            if e["source"] == "watchlist"
        ],
    }
    if selection is not None:
        report["selection"] = selection
    return report


# ============================================================
# 主入口
# ============================================================


def main() -> int:
    parser = argparse.ArgumentParser(description="实盘数据管线 — 策略信号生成")
    parser.add_argument(
        "--output",
        "-o",
        default=str(_SCRIPT_SERVICE_DIR / "output" / "live_signals.json"),
        help="输出 JSON 路径",
    )
    parser.add_argument(
        "--stocks", "-s", default="", help="指定股票代码（逗号分隔），为空则自动从 Claw 读取"
    )
    parser.add_argument(
        "--universe",
        choices=["all", "auto"],
        default="all",
        help="候选池：all=全市场选股（默认）；auto=Claw 持仓+观察列表+旧优化池",
    )
    parser.add_argument("--verbose", "-v", action="store_true", help="详细输出")
    args = parser.parse_args()
    # --stocks 显式指定时属于手动清单，不做全市场排名/选股
    universe_mode = args.universe if not args.stocks else "auto"

    if args.verbose:
        logging.getLogger().setLevel(logging.DEBUG)

    # 1. 确定股票列表
    snapshot = read_claw_snapshot(read_watchlist=not args.stocks)
    if args.stocks:
        stocks = []
        for code in args.stocks.split(","):
            code = code.strip()
            if not code:
                continue
            code = normalize_ts_code(code)
            stocks.append({"ts_code": code, "name": code, "source": "manual"})
        logger.info("手动指定 %d 只股票", len(stocks))
    elif universe_mode == "all":
        stocks = build_full_market_stock_list()
        logger.info(
            "全市场股票池: %d 只（daily_quote 近 %d 天 ≥%d 根日线，剔除科创/北交/ETF）",
            len(stocks),
            FULL_MARKET_WINDOW_DAYS,
            FULL_MARKET_MIN_BARS,
        )
    else:
        stocks = build_stock_list(snapshot)
        # 如果 Claw 数据不到，从已优化参数列表补充
        if len(stocks) < 5:
            # 2026-12-21 修：必须按模块属性读取缓存。此前 `from ... import _STOCK_PARAMS_CACHE`
            # 在 import 时绑定到 None（模块级初始值），_ensure_stock_params_loaded() 重新赋值
            # 模块全局后本地名字仍是 None → 优化池永远补 0 只（候选池只剩 watchlist 1 只）。
            from services import param_grids

            param_grids._ensure_stock_params_loaded()
            added = 0
            for key in sorted(param_grids._STOCK_PARAMS_CACHE or {}):
                if key.startswith("vwm:"):
                    ts_code = key.split(":", 1)[1]
                    if ts_code not in {s["ts_code"] for s in stocks} and added < 15:
                        stocks.append(
                            {"ts_code": ts_code, "name": ts_code, "source": "optimized_pool"}
                        )
                        added += 1
        logger.info("自动获取 %d 只股票（持仓+观察+已优化池）", len(stocks))

    if not stocks:
        # 空股票列表必是上游数据不可用（Claw 快照读不到且优化池为空）；
        # 不能安静产出 0 只报告并退出 0（P0-3 同类：Claw 侧会当成正常轮次）。
        logger.error("股票列表为空（Claw 数据不可用且优化池无可用标的），不生成信号，退出码 1")
        return 1

    if len(stocks) > 50:
        logger.info("股票列表: %d 只（省略明细）", len(stocks))
    else:
        logger.info("股票列表: %s", [s["ts_code"] for s in stocks])

    # 2. 获取实时行情
    logger.info("获取实时行情...")
    quotes = fetch_realtime_quotes(stocks)
    logger.info("  成功获取 %d/%d 只", len(quotes), len(stocks))

    if universe_mode == "all":
        # 本地 stock_info 为空：股票简称只能从行情取；顺带剔除 ST/*ST/退市
        kept = []
        for s in stocks:
            name = str((quotes.get(s["ts_code"]) or {}).get("name") or "")
            if is_risk_name(name):
                continue
            if name:
                s["name"] = name
            kept.append(s)
        logger.info("剔除 ST/退市 %d 只，剩余 %d 只", len(stocks) - len(kept), len(kept))
        stocks = kept

    # 3. 获取历史数据 → 生成信号
    logger.info("生成策略信号...")
    signals = {}
    for s in stocks:
        ts = s["ts_code"]
        history = fetch_history(ts)
        if not history:
            logger.debug("  %s: 无历史数据", ts)
            continue
        sig = compute_signals(ts, history, quotes.get(ts, {}))
        sig["realtime"] = quotes.get(ts, {})
        signals[ts] = sig

        combo = sig.get("combo", {})
        action = signal_to_action(combo.get("signal", 0))
        if action != "HOLD":
            logger.info("  %s (%s): → %s", ts, s.get("name", ""), action)

    # 4. 生成报告
    report = generate_report(stocks, signals, snapshot, quotes=quotes, universe=universe_mode)
    summary = report["summary"]
    for warning in report["warnings"]:
        logger.warning("%s", warning)

    if summary["valid_signals"] == 0:
        # 全部标的无有效信号 = 行情/历史数据链路故障，不是「全市场 HOLD」；
        # 写文件/同步共享卷都会把空报告当正常结论，故直接失败退出（Claw 侧据此回退并告警）。
        logger.error(
            "全部 %d 只股票无有效信号（无历史数据/数据不足），不输出不发布，退出码 2",
            summary["total_stocks"],
        )
        return 2

    if summary["no_data_signals"]:
        logger.warning(
            "部分股票无有效信号: %d/%d 只（见 summary.no_data_signals）",
            summary["no_data_signals"],
            summary["total_stocks"],
        )

    # 5. 输出
    output_path = Path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(report, ensure_ascii=False, indent=2))
    logger.info("信号输出: %s", output_path)

    # 5b. 信号账本（3-1a 影子账本）：按幂等键写入 signal_log（BUY/SELL 才入账）；
    # 写库失败只告警，不改变报告文件、共享目录同步与退出码契约。
    try:
        from services.signal_ledger import persist_report_signals

        ledger = persist_report_signals(report)
        if ledger.get("status") == "ok":
            logger.info(
                "信号账本: inserted=%d skipped=%d run_id=%s",
                ledger.get("inserted", 0),
                ledger.get("skipped", 0),
                ledger.get("run_id", ""),
            )
        else:
            logger.warning("信号账本写入未完成: %s", ledger.get("error", "unknown"))
    except Exception as exc:  # noqa: BLE001
        logger.warning("信号账本写入异常（不影响报告输出）: %s", type(exc).__name__)

    # 5c. 点时证据账本（5-1）：记录信号输入证据快照（point_in_time / 原文样本可回源）；
    # 写库失败只告警，不改变报告文件、共享目录同步与退出码契约。
    try:
        from services.evidence_ledger import persist_report_evidence

        evidence = persist_report_evidence(report)
        if evidence.get("status") == "ok":
            logger.info(
                "证据账本: inserted=%d skipped=%d",
                evidence.get("inserted", 0),
                evidence.get("skipped", 0),
            )
        else:
            logger.warning("证据账本写入未完成: %s", evidence.get("error", "unknown"))
    except Exception as exc:  # noqa: BLE001
        logger.warning("证据账本写入异常（不影响报告输出）: %s", type(exc).__name__)

    # 5d. 模拟盘纸面成交（2026-12-20 授权；2026-12-21 用户「模拟盘给最高授权操作不做限制」）：
    # 仅 SIM_001、默认关闭；PAPER_TRADE_ENABLED=true 时按报告信号（有正价格即可）经
    # execution-service 模拟成交（不限仓位/只数/情绪/生命周期）。失败只告警，不改变报告文件、
    # 共享目录同步与退出码契约。
    try:
        from services.paper_trader import is_paper_trading_enabled, run_paper_trading

        if is_paper_trading_enabled():
            paper = run_paper_trading(
                report,
                engine=get_engine(),
                output_dir=output_path.parent,
            )
            counts = paper.get("counts", {})
            logger.info(
                "模拟盘成交: status=%s planned=%s filled=%s rejected=%s skipped=%s file=%s",
                paper.get("status"),
                counts.get("planned", 0),
                counts.get("filled", 0),
                counts.get("rejected", 0),
                counts.get("skipped", 0),
                paper.get("summary_path", ""),
            )
        else:
            logger.info("模拟盘成交: 未启用（PAPER_TRADE_ENABLED 为 false/未设置）")
    except Exception as exc:  # noqa: BLE001
        logger.warning("模拟盘成交执行异常（不影响报告输出）: %s", type(exc).__name__)

    logger.info(
        "摘要: %d BUY / %d SELL / %d HOLD（有效 %d / 无数据 %d / 共 %d）",
        summary["buy_signals"],
        summary["sell_signals"],
        summary["hold_signals"],
        summary["valid_signals"],
        summary["no_data_signals"],
        summary["total_stocks"],
    )

    # 打印 BUY 信号（全市场模式可能上百条，stdout 只列前 20 条）
    _print_cap = 20
    if report["buy"]:
        print("\n🔴 BUY 信号:")
        for b in report["buy"][:_print_cap]:
            print(f"  {b['ts_code']} {b['name']}")
        if len(report["buy"]) > _print_cap:
            print(f"  ... 共 {len(report['buy'])} 只，仅打印前 {_print_cap}")

    if report["sell"]:
        print("\n🟢 SELL 信号:")
        for s in report["sell"][:_print_cap]:
            print(f"  {s['ts_code']} {s['name']}")
        if len(report["sell"]) > _print_cap:
            print(f"  ... 共 {len(report['sell'])} 只，仅打印前 {_print_cap}")

    # 同步到共享目录（供 Claw 消费）
    shared_dir = Path("/shared/claw_data")
    if shared_dir.exists():
        (shared_dir / "live_signals.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2)
        )
        logger.info("同步到: %s/live_signals.json", shared_dir)

    return 0


if __name__ == "__main__":
    sys.exit(main())
