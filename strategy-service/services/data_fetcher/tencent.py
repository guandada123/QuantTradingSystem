"""data_fetcher 腾讯财经 K 线 API（主源，HTTP 公开接口）。"""

import json
import os
import time
import urllib.request

from shared.structured_log import get_logger

from .cache import _cache_dir, _get_cache_ttl, _mem_cache, _mem_cache_key
from .constants import _TENCENT_HOSTS
from .db import _fetch_kline_from_db

logger = get_logger("services.data_fetcher")


def fetch_kline_tencent(ts_code: str, start_date: str, end_date: str) -> list[dict]:
    """通过腾讯财经 API 获取历史K线（最稳定，有本地缓存）

    2026-09-03 变更：本地库 daily_quote 优先。
    原因：腾讯 fqkline 两域名（web.ifzq / ifzq）对单 IP 有 WAF 频控，
    全市场 4579 只串行请求约 2000 次后稳定返回 HTTP 501，回测必然跑不完。
    本地库覆盖 5044 只 / 304 万行，且与腾讯前复权数据逐笔一致
    （已用 000001.SZ 2026-09-02 校验：OHLC/量完全对齐），
    故改本地优先；网络源保留为库缺失/库过旧时的补充。

    Args:
        ts_code: 股票代码（如 000001.SZ）
        start_date: 起始日期 YYYYMMDD 或 YYYY-MM-DD
        end_date: 结束日期 YYYYMMDD 或 YYYY-MM-DD

    Returns:
        K线数据列表 [{trade_date, open, close, high, low, vol, amount}, ...]
    """
    start_clean = start_date.replace("-", "")
    end_clean = end_date.replace("-", "")

    mem_key = _mem_cache_key("tx", ts_code, start_clean, end_clean)

    # === L0 内存缓存（最廉价，必须排在最前）===
    # 2026-09-03 修正: 初版把本地库查询排在内存缓存之前, 导致每次调用都打一次 DB,
    #   内存缓存形同虚设(回归测试 test_local_db_hit_populates_mem_cache 实锤:
    #   同参数二次调用仍触发第二次查库)。同参数在 11 策略 × N 只股票下会被反复命中,
    #   顺序错了等于把 DB QPS 放大一个量级。
    cached = _mem_cache.get(mem_key)
    if cached is not None:
        logger.debug("MemCache HIT: tx:%s [%s~%s]", ts_code, start_clean, end_clean)
        result: list[dict] = cached
        return result

    # === L1 本地库 daily_quote（无网络/无频控）===
    local = _fetch_kline_from_db(ts_code, start_clean, end_clean)
    if local:
        _mem_cache[mem_key] = local
        return local

    # 腾讯API需要 YYYY-MM-DD 格式
    start_fmt = f"{start_clean[:4]}-{start_clean[4:6]}-{start_clean[6:8]}"
    end_fmt = f"{end_clean[:4]}-{end_clean[4:6]}-{end_clean[6:8]}"

    # 归一化非标代码格式: SZ002636/SH603002 -> 002636.SZ/603002.SH
    # 根因: daily_kline 表混用两套格式, 非标码会被误判为北交所(bj)导致腾讯API请求失败
    _ts = ts_code.strip().upper()
    if "." not in _ts and len(_ts) >= 8 and _ts[:2] in ("SZ", "SH", "BJ"):
        _mkt, _num = _ts[:2], _ts[2:]
        _suffix = {"SZ": "SZ", "SH": "SH", "BJ": "BJ"}[_mkt]
        _ts = f"{_num}.{_suffix}"
    symbol = _ts.split(".", maxsplit=1)[0]
    suffix = _ts.rsplit(".", maxsplit=1)[-1].upper() if "." in _ts else "SZ"
    market_prefix = "sz" if suffix == "SZ" else "sh" if suffix == "SH" else "bj"
    code = f"{market_prefix}{symbol}"

    # 文件缓存（带 TTL 检查）
    cache_dir = _cache_dir()
    cache_file = os.path.join(cache_dir, f"tx_{symbol}_{start_clean}_{end_clean}.json")
    cache_ttl = _get_cache_ttl()

    try:
        if os.path.exists(cache_file):
            age = time.time() - os.path.getmtime(cache_file)
            if age < cache_ttl:
                with open(cache_file, encoding="utf-8") as f:
                    data = json.load(f)
                # 预热内存缓存
                _mem_cache[mem_key] = data
                result = data
                return result
            else:
                logger.debug(
                    "缓存过期，重新获取: %s (age=%.0fs > ttl=%ds)", cache_file, age, cache_ttl
                )
    except Exception:
        logger.debug("腾讯K线: 缓存读取失败，跳过", cache_file=str(cache_file))

    data = None
    for attempt in range(3):
        # 逐次轮转 host：第一个失败(WAF 501/超时)时自动切备用域名
        base = _TENCENT_HOSTS[attempt % len(_TENCENT_HOSTS)]
        url = f"{base}?param={code},day,{start_fmt},{end_fmt},500,qfq"
        req = urllib.request.Request(
            url,
            headers={"User-Agent": "Mozilla/5.0", "Referer": "https://gu.qq.com/"},
        )
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                data = json.loads(resp.read().decode())
            # HTTP 200 但业务码异常(WAF 拦截会返回非 0)→ 视同失败，切下一个 host
            if data and data.get("code") == 0:
                break
            data = None
        except Exception as e:
            logger.debug("腾讯K线第 %d 次尝试失败 host=%s: %s", attempt + 1, base, e)
            data = None
        if attempt < 2:
            time.sleep(0.5 * (attempt + 1))

    if data and data.get("code") == 0:
        stock_data = data.get("data", {}).get(code, {})
        qfq_key = "qfqday"
        rows = stock_data.get(qfq_key, [])
        if not rows:
            rows = stock_data.get("day", [])

        if rows:
            klines = []
            for row in rows:
                try:
                    klines.append(
                        {
                            "trade_date": str(row[0]),
                            "open": float(row[1]),
                            "close": float(row[2]),
                            "high": float(row[3]),
                            "low": float(row[4]),
                            "vol": int(float(row[5])),
                            "amount": 0.0,
                        }
                    )
                except (IndexError, ValueError, TypeError) as e:
                    logger.warning("腾讯K线行解析失败: %s，数据: %s", e, row)
                    continue

            try:
                with open(cache_file, "w", encoding="utf-8") as f:
                    json.dump(klines, f, ensure_ascii=False)
            except Exception:
                logger.debug("腾讯K线: 缓存写入失败", cache_file=cache_file)

            logger.info(f"Tencent: {ts_code} 获取 {len(klines)} 条K线")
            _mem_cache[mem_key] = klines
            return klines

    logger.warning(
        f"Tencent: {ts_code} [{start_date}~{end_date}] 3 次尝试均失败/返回空，返回空列表"
    )
    return []
