"""数据质量库探测辅助：SQL 标识符白名单、探活超时与时间戳规整。"""

import logging
import re
from datetime import UTC, date, datetime
from typing import Any

logger = logging.getLogger("data-quality")


# 合法 SQL 标识符（表名/列名白名单，防拼接注入）
_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")

# 数据源探活超时（秒）。akshare → requests **不带 timeout**，远端黑洞时会一直挂：
# 2026-11-25 06:46:46→06:48:04 实测阻塞 78s，健康探针两次 10s 超时后误报
# 「🚨 服务宕机: strategy-service」。故探活必须移出事件循环（见 check_data_source_online）。
DATA_SOURCE_PROBE_TIMEOUT = 15.0


def _probe_akshare_online() -> bool:
    """同步探活（阻塞）：只允许在线程池里执行，绝不在事件循环里直接调用。"""
    import akshare as ak

    # 轻量调用，避免 stock_zh_index_spot_em 远端断连
    df = ak.stock_zh_index_daily(symbol="sh000001")
    return len(df) > 0


def _coerce_ts(value: Any) -> datetime | None:
    """把驱动返回的时间戳规整为 ``datetime``；无法解析返回 ``None``。

    为什么需要它（2026-10-11 实测）：``MAX(col)`` 是 **SQL 表达式**，
    SQLAlchemy 不会给它套用列类型 → SQLite 的 DATETIME/TEXT 列**原样返回 str**
    （实测 `stock_pool.updated_at` → `'2026-06-19 15:39:22'`），
    而下游 ``to_beijing(last)`` 需要 datetime → 抛
    ``AttributeError: 'str' object has no attribute 'tzinfo'``，
    整个数据质量巡检循环每 5 分钟崩一次（被 run_loop 的 except 吞成一条 error 日志）。
    """
    if isinstance(value, datetime):
        return value
    if isinstance(value, date):  # datetime 已在上分支拦下；此处是纯 date
        return datetime(value.year, value.month, value.day)
    if isinstance(value, str):
        s = value.strip().replace("T", " ")[:19]
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
            try:
                return datetime.strptime(s, fmt)
            except ValueError:
                continue
        return None
    if isinstance(value, int | float) and not isinstance(value, bool):
        try:
            return datetime.fromtimestamp(float(value), tz=UTC).replace(tzinfo=None)
        except (OverflowError, OSError, ValueError):
            return None
    return None
