"""数据质量监控器探测 mixin：数据源探活、库真值探测与新鲜度检查。"""

import asyncio
import logging
from datetime import datetime

from shared.trading_calendar import to_beijing

from .contracts import _DataQualityMonitorContract
from .metrics import data_freshness_seconds, source_online
from .models import DataQualityRule, _Probe
from .probes import (
    _IDENT_RE,
    DATA_SOURCE_PROBE_TIMEOUT,
    _coerce_ts,
    _probe_akshare_online,
)

logger = logging.getLogger("data-quality")


class _MonitorProbesMixin(_DataQualityMonitorContract):
    """数据源探活、库真值探测与新鲜度检查"""

    async def check_data_source_online(self, source_name: str) -> bool:
        """检查数据源是否在线（阻塞探活走线程池，事件循环不再被占）。

        2026-11-25 修复（T-INS-0d116c2f5c2e 根因）：akshare 走 requests 且不设
        timeout，原来这个同步调用直接跑在事件循环里，sina 不可达时整条 FastAPI 事件
        循环被挂住（实测 06:46:46→06:48:04 共 78s 零日志），`/health` 无法响应 →
        健康探针两次 10s 超时 → 误报「服务宕机」。改为 `asyncio.to_thread` +
        `asyncio.wait_for` 外层超时：循环始终可响应，卡死的探活最多占
        DATA_SOURCE_PROBE_TIMEOUT 秒就判离线。
        """
        try:
            if source_name == "akshare":
                online = await asyncio.wait_for(
                    asyncio.to_thread(_probe_akshare_online),
                    timeout=DATA_SOURCE_PROBE_TIMEOUT,
                )
            else:
                # Tushare 不在这里做实际连接测试；未知源沿用旧行为按在线
                online = True

            source_online.labels(source_name=source_name).set(1 if online else 0)
            return online
        except TimeoutError:
            logger.warning(
                f"数据源 {source_name} 探活超时（>{DATA_SOURCE_PROBE_TIMEOUT:.0f}s）："
                "已在线程池执行，事件循环未被阻塞，按离线计"
            )
            source_online.labels(source_name=source_name).set(0)
            return False
        except Exception as e:
            logger.warning(f"数据源 {source_name} 离线: {e}")
            source_online.labels(source_name=source_name).set(0)
            return False

    def _probe_latest(self, rule: DataQualityRule) -> tuple[str, datetime | None]:
        """探测该数据源在数据库中的真实最后更新时间。

        Returns:
            ``(_Probe.OK, ts)`` / ``(_Probe.EMPTY, None)`` / ``(_Probe.ERROR, None)``
            / ``(_Probe.UNMAPPED, None)``
        """
        if not (rule.db_table and rule.db_ts_col):
            return _Probe.UNMAPPED, None
        # 表名/列名无法参数化，只能拼进 SQL —— 故用白名单把输入锁死成合法标识符
        if not (_IDENT_RE.match(rule.db_table) and _IDENT_RE.match(rule.db_ts_col)):
            logger.warning(f"数据质量: {rule.source} 的库表标识不合法，跳过库探测")
            return _Probe.UNMAPPED, None
        try:
            from models.database import get_db_session
            from sqlalchemy import text

            with get_db_session() as db:
                # noqa: S608 - 表名/列名已由 _IDENT_RE 白名单校验，非外部输入
                raw = db.execute(
                    text(f"SELECT MAX({rule.db_ts_col}) FROM {rule.db_table}")  # noqa: S608
                ).scalar()
        except Exception as e:  # noqa: BLE001 - 探测失败不得拖垮巡检主循环
            logger.warning(f"数据质量: 查询 {rule.source} 最新时间失败: {e}")
            return _Probe.ERROR, None
        if raw is None:
            return _Probe.EMPTY, None

        ts = _coerce_ts(raw)
        if ts is None:
            # 有值但类型无法解析 → 显式「不可判定」，绝不把原始值传给下游
            logger.warning(
                f"数据质量: {rule.source} 的时间戳无法解析"
                f"（{type(raw).__name__}: {raw!r}）→ 按不可判定计"
            )
            return _Probe.ERROR, None
        return _Probe.OK, ts

    def _probe_completeness(self, rule: DataQualityRule) -> tuple[bool, int]:
        """最新分区的行数是否达门槛 —— 识别"写了但只写了一部分"的截断写入。

        2026-09-04 加。`_probe_latest()` 取的是 ``MAX(updated_at)``，那是个
        **写入时间戳**：灌库任务只写进 44/5044 只时，它照样返回"刚刚更新"，
        于是新鲜度检查对截断**完全免疫**（09-02~09-04 事故中每日行情规则连绿 3 天，
        而当日数据只有 0.9%）。完整度必须单独按分区查行数。

        Returns:
            ``(是否达标, 最新分区行数)``。未配置该检查或探测失败时返回 ``(True, -1)``
            —— 探测失败不阻断新鲜度判定，交给 ``_probe_latest`` 兜底，避免把
            "查不到完整度"放大成"数据不新鲜"的误报。
        """
        if not (rule.db_group_col and rule.min_rows_per_day > 0):
            return True, -1
        if not (rule.db_table and _IDENT_RE.match(rule.db_table)):
            logger.warning(f"数据质量: {rule.source} 的库表名不合法，跳过完整度探测")
            return True, -1
        if not _IDENT_RE.match(rule.db_group_col):
            logger.warning(f"数据质量: {rule.source} 的分区列名不合法，跳过完整度探测")
            return True, -1
        try:
            from models.database import get_db_session
            from sqlalchemy import text

            with get_db_session() as db:
                # noqa 必须落在首个 f-string 片段那一行 —— ruff 把 S608 报在
                # 隐式字符串拼接的起始行，写在 text( 那行不生效。
                row = db.execute(
                    text(
                        f"SELECT {rule.db_group_col}, COUNT(*) FROM {rule.db_table} "  # noqa: S608
                        f"GROUP BY {rule.db_group_col} "
                        f"ORDER BY {rule.db_group_col} DESC LIMIT 1"
                    )
                ).first()
        except Exception as e:  # noqa: BLE001 - 探测失败不得拖垮巡检主循环
            logger.warning(f"数据质量: 查询 {rule.source} 完整度失败: {e}")
            return True, -1

        if row is None:
            return True, -1
        n = int(row[1])
        if n < rule.min_rows_per_day:
            logger.warning(
                "数据质量: %s 最新分区 %s 仅 %d 行 < 门槛 %d → 数据不完整"
                "（灌库任务大概率被中断，当日回测结论不可信）",
                rule.source,
                row[0],
                n,
                rule.min_rows_per_day,
            )
            return False, n
        return True, n

    async def check_freshness(self, rule: DataQualityRule) -> tuple[bool, float]:
        """检查数据新鲜度，返回 (是否正常, 延迟秒数)

        延迟一律按**北京时间**计算：库里的时间列是 naive，容器内写入方按 UTC
        落库，直接用 ``_now() - last`` 在不同时区下会得到不同结果。
        """
        # 盘中数据源：非交易时段本就不会更新，判陈旧只会制造噪音
        if rule.market_hours_only and not self.is_trading_hours():
            return True, 0.0

        status, ts = self._probe_latest(rule)
        if status == _Probe.ERROR:
            # 查不到真值 → 无法判定，按不通过计（fail-safe）
            return False, float("inf")
        if status == _Probe.EMPTY:
            # 表存在但 0 行：从未采集过，不是"旧"，是"没有"
            return False, float("inf")

        # 完整度优先于新鲜度：数据"刚写入"不等于"写全了"。
        # 灌库被中断时 updated_at 是新的，但只有 0.9% 的标的 —— 这种状态比陈旧更危险，
        # 因为它会让下游静默跑出错误结论（2026-09-02~09-04）。
        complete, _rows = self._probe_completeness(rule)
        if not complete:
            return False, float("inf")

        last = ts if status == _Probe.OK else self.last_update.get(rule.source)
        if last is None:
            # 从未更新过的数据源
            return False, float("inf")

        now = to_beijing(self._now())
        delay = (now - to_beijing(last)).total_seconds()

        # 非交易日跳过检查
        if not self.is_trading_day() and not rule.check_weekend:
            return True, delay

        max_delay = rule.max_freshness_minutes * 60
        is_fresh = delay < max_delay

        data_freshness_seconds.labels(data_source=rule.source).set(delay)
        return is_fresh, delay
