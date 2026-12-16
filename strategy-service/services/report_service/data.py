"""ReportService 数据 mixin：行情获取、回测窗口与数据完整度探测。"""

import logging
import time as _time
from datetime import date, timedelta
from typing import Any

from sqlalchemy import text

from .contracts import _ReportServiceContract

logger = logging.getLogger(__name__)


class _DataMixin(_ReportServiceContract):
    """回测数据获取与新鲜度探测"""

    # 回测窗口长度（天），按报告类型。理由见 _default_start_date 的实测表格：
    # 窗口必须长到让慢策略能产生 ≥5 笔交易，否则 min_trades 过滤恒为空、
    # Top5 只能退回单笔噪声。daily_quote 自 2023-01-03 起有数据，3 年窗口安全。
    WINDOW_DAYS: dict[str, int] = {"daily": 730, "weekly": 730, "monthly": 1095}

    # 数据完整度探测缓存: (timestamp, result)，1 小时内复用（见 _probe_data_freshness）
    _DATA_FRESHNESS_CACHE: tuple[float, dict] | None = None

    def _fetch_backtest_data(self, ts_code: str, start: str, end: str) -> list[dict]:
        """获取真实回测K线数据（腾讯财经 → 东方财富 → DataService）"""
        try:
            from services.data_fetcher import fetch_kline_eastmoney, fetch_kline_tencent

            data = fetch_kline_tencent(ts_code, start, end)
            if data:
                result: list[dict] = data
                return result

            data = fetch_kline_eastmoney(ts_code, start, end)
            if data:
                result = data
                return result
        except Exception as e:
            logger.warning(f"[Report] 公开行情源获取失败 {ts_code}: {e}")

        try:
            from core.config import settings

            from services.data_service import DataService

            ds = DataService(tushare_token=settings.TUSHARE_TOKEN or None)
            if hasattr(ds, "get_stock_daily_quote"):
                data = ds.get_stock_daily_quote(ts_code, start, end)
                return data or []
        except Exception as e:
            logger.warning(f"[Report] DataService获取失败 {ts_code}: {e}")

        logger.warning(f"[Report] 无真实行情数据 {ts_code}")
        return []

    def _default_start_date(self, report_type: str, end_date: str) -> str:
        """根据报告类型计算回测起始日期

        ⚠️ 2026-09-04 调整：三档窗口全面加长（90/180/365 → 730/730/1095）。

        原值太短，短到**统计上不可能得出结论**。实测（150 只 × 11 策略 = 1650 次回测）：

        | 窗口  | ≥3 笔 | ≥5 笔 | ≥8 笔 |
        |-------|-------|-------|-------|
        | 90 天 | 1.5%  | 0.0%  | 0.0%  |
        | 365 天| 38.3% | 9.9%  | 0.4%  |
        | 730 天| 58.1% | 27.0% | 5.3%  |

        90 天 ≈ 61 个交易日，慢策略（ma-cross 5/20、macd、kdj）在 3 个月里只产生 0~2 个
        信号 → **没有任何一次回测能达到 5 笔** → generate_daily_brief 里 `min_trades>=5`
        的过滤**必然落空**，只能保底退回单笔结果（total_trades=1、win_rate=100%、
        sharpe 20~60 的纯噪声）。这就是连续 5 天（08-31~09-04）Top5 全是单笔假象的根因
        —— 不是排序问题，是**样本里根本没有够格的候选**。

        取 730 天后约 27% 的回测达到 ≥5 笔，全池约 3700 条合格候选，Top5 才真正有意义。
        代价：150 只从 2.2s → 3.0s，全量约 13s → 40s 量级，可接受。

        注：这是**滚动窗口**（报告的 report_date 仍是当天），不是把日报改成年报。
        """
        end = date.fromisoformat(end_date)
        if report_type == "daily":
            return (end - timedelta(days=self.WINDOW_DAYS["daily"])).isoformat()
        if report_type == "weekly":
            return (end - timedelta(days=self.WINDOW_DAYS["weekly"])).isoformat()
        return (end - timedelta(days=self.WINDOW_DAYS["monthly"])).isoformat()

    @classmethod
    def _probe_data_freshness(cls, min_complete_rows: int = 1000) -> dict[str, Any]:
        """探测 daily_quote 的数据完整度，供 brief 标注真实数据截止日。

        背景(2026-09-04): 灌库任务中断时每天只写 44 行(按代码升序, 死在同一处),
        而 MAX(trade_date) 仍会返回一个"看起来最新"的日期 → 所有新鲜度检查都被骗过。
        因此判"完整"必须用行数门槛, 与 _load_stock_pool 的基准日口径保持一致。

        Returns:
            {
              "data_as_of": str|None,          # 最后一个完整交易日
              "data_stale": bool,              # 是否有滞后(存在不完整/缺失的会话)
              "incomplete_sessions": list[str], # 晚于 data_as_of 的不完整交易日(升序)
            }
        """
        from models.database import get_db_session

        # 进程内缓存 1 小时, 避免每次调用都扫全表
        _now_ts = _time.time()
        _cache = cls._DATA_FRESHNESS_CACHE
        if _cache and _now_ts - _cache[0] < 3600:
            return _cache[1]

        result: dict[str, Any] = {
            "data_as_of": None,
            "data_stale": False,
            "incomplete_sessions": [],
        }
        try:
            with get_db_session() as db:
                rows = db.execute(
                    text("""SELECT trade_date, COUNT(*) FROM daily_quote
                            GROUP BY trade_date ORDER BY trade_date DESC LIMIT 30""")
                ).fetchall()
            if not rows:
                return result

            last_complete = next((d for d, c in rows if c >= min_complete_rows), None)
            # 一个完整交易日都没有 → data_as_of 保持 None，绝不能拿残缺日冒充截止日
            if last_complete is not None:
                result["data_as_of"] = str(last_complete)
                incomplete = [str(d) for d, _ in rows if d > last_complete]
            else:
                incomplete = [str(d) for d, _ in rows]
            result["incomplete_sessions"] = sorted(incomplete)
            result["data_stale"] = bool(result["incomplete_sessions"])
        except Exception as e:  # noqa: BLE001
            logger.warning(f"[ReportService] 数据完整度探测失败: {e}")

        cls._DATA_FRESHNESS_CACHE = (_now_ts, result)
        return result
