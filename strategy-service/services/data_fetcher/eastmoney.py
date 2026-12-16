"""data_fetcher 东方财富 K 线 API（备份源，HTTPS）。"""

import json
import os
import time
import urllib.request

from shared.structured_log import get_logger

from .cache import _cache_dir, _get_cache_ttl, _mem_cache, _mem_cache_key
from .constants import _EASTMONEY_BASE
from .probe import source_is_up

logger = get_logger("services.data_fetcher")


def fetch_kline_eastmoney(ts_code: str, start_date: str, end_date: str) -> list[dict]:
    """通过东方财富 API 获取历史K线（备份源）"""
    start_clean = start_date.replace("-", "")
    end_clean = end_date.replace("-", "")

    # 已知宕掉的**备份源**直接短路：避免"每标的 ×3 次重试 + 每次一条 WARN"的噪音
    # （2026-10-11：东财端点对本机不可达，实测恒空）
    if not source_is_up("eastmoney"):
        return []

    # === L1 内存缓存 ===
    mem_key = _mem_cache_key("em", ts_code, start_clean, end_clean)
    cached = _mem_cache.get(mem_key)
    if cached is not None:
        logger.debug("MemCache HIT: em:%s [%s~%s]", ts_code, start_clean, end_clean)
        result: list[dict] = cached
        return result

    symbol = ts_code.split(".", maxsplit=1)[0]
    market = "1" if symbol.startswith(("6", "68")) else "0"
    secid = f"{market}.{symbol}"

    cache_dir = _cache_dir()
    cache_file = os.path.join(cache_dir, f"kline_{symbol}_{start_clean}_{end_clean}.json")
    cache_ttl = _get_cache_ttl()

    try:
        if os.path.exists(cache_file):
            age = time.time() - os.path.getmtime(cache_file)
            if age < cache_ttl:
                with open(cache_file, encoding="utf-8") as f:
                    data = json.load(f)
                _mem_cache[mem_key] = data
                result = data
                return result
            else:
                logger.debug(
                    "东方财富缓存过期，重新获取: %s (age=%.0fs > ttl=%ds)",
                    cache_file,
                    age,
                    cache_ttl,
                )
    except Exception:
        logger.debug("东方财富K线: 缓存读取失败，跳过", cache_file=cache_file)

    url = (
        f"{_EASTMONEY_BASE}?"
        f"fields1=f1,f2,f3,f4,f5,f6&fields2=f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61&"
        f"ut=2887a9128e9d96a09a7f33fe1e6097c7&"
        f"secid={secid}&klt=101&fqt=1&"
        f"beg={start_clean}&end={end_clean}&lmt=500"
    )

    req = urllib.request.Request(
        url,
        headers={"User-Agent": "Mozilla/5.0", "Referer": "https://quote.eastmoney.com/"},
    )

    data = None
    for attempt in range(2):
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                data = json.loads(resp.read().decode())
                break
        except Exception as e:
            logger.debug("东方财富K线第 %d 次尝试失败: %s", attempt + 1, e)
            if attempt < 1:
                time.sleep(0.5)

    if data and data.get("data") and data["data"].get("klines"):
        klines = []
        for line in data["data"]["klines"]:
            try:
                parts = line.split(",")
                klines.append(
                    {
                        "trade_date": str(parts[0]),
                        "open": float(parts[1]),
                        "close": float(parts[2]),
                        "high": float(parts[3]),
                        "low": float(parts[4]),
                        "vol": int(float(parts[5])),
                        "amount": float(parts[6]),
                    }
                )
            except (IndexError, ValueError, TypeError) as e:
                logger.warning("东方财富K线行解析失败: %s，原始行: %s", e, line)
                continue

        try:
            with open(cache_file, "w", encoding="utf-8") as f:
                json.dump(klines, f, ensure_ascii=False)
        except Exception:
            logger.debug("东方财富K线: 缓存写入失败", cache_file=cache_file)

        logger.info(f"Eastmoney: {ts_code} 获取 {len(klines)} 条K线")
        _mem_cache[mem_key] = klines
        return klines

    logger.warning(
        f"Eastmoney: {ts_code} [{start_date}~{end_date}] 2 次尝试均失败/返回空，返回空列表"
    )
    return []
