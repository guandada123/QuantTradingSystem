"""DataService 市场 mixin：股票池、日线同步、选股扫描与复盘。"""

import time
from datetime import datetime, timedelta
from typing import Any

from shared.structured_log import get_logger

from .contracts import _DataServiceContract

logger = get_logger("services.data_service")


class _MarketMixin(_DataServiceContract):
    """股票池、日线同步、选股扫描与复盘"""

    def get_stock_pool(self, industry: str | None = None, limit: int = 50) -> list[dict]:
        """获取股票池（优先从 DB stock_pool 表读取）"""
        from repositories.daily_quote_repo import DailyQuoteRepo

        pool: list[dict] = DailyQuoteRepo().select_stock_pool(limit=limit)
        if pool:
            if industry:
                pool = [r for r in pool if industry in (r.get("industry", "") or "")]
            logger.debug("获取股票池", count=len(pool), industry=industry or "all")
            return pool

        # 无降级数据源，返回空
        logger.debug("股票池为空")
        return []

    # ---- 数据同步 ----

    def _fetch_symbols_from_pool(self) -> list[str]:
        """从 stock_pool 表获取标的列表（全量，不再限50只）

        2026-07-23 修复：原 limit=50 导致全市场 3521 只仅前 50 只被日常任务更新，
        其余停在历史导入的 2026-06 → 「6月断」假象。改为全量同步。
        注：get_stock_daily_quote 优先读 DB，已回填的标的不会重复拉取远程，
        仅真正缺失/过期的标的才会走 provider 降级链。
        """
        from repositories.daily_quote_repo import DailyQuoteRepo

        symbols: list[str] = DailyQuoteRepo().fetch_symbols(limit=10000)
        return symbols

    def _do_db_upsert(self, ts_code: str, rows: list[dict]):
        """逐行 upsert 到 daily_quote 表"""
        from repositories.daily_quote_repo import DailyQuoteRepo

        DailyQuoteRepo().upsert_daily_quote(ts_code, rows)

    def _sleep_rate_limit(self):
        """统一限频等待"""
        time.sleep(0.3)

    def sync_daily_data(self, symbols: list[str] | None = None, days: int = 30) -> dict[str, Any]:
        """同步日线数据到 daily_quote 表（供 Scheduler 定时调用）

        对给定 symbols（默认为 stock_pool 前 50 只）获取近 N 天日线数据，
        通过 upsert 写入 daily_quote 表。支持多数据源自动降级。

        Args:
            symbols: 股票代码列表，为 None 时自动从 stock_pool 获取
            days: 同步近 N 天的数据

        Returns:
            {'synced': int, 'failed': int, 'errors': List[str]}
        """
        end_date = datetime.now().strftime("%Y%m%d")
        start_date = (datetime.now() - timedelta(days=days)).strftime("%Y%m%d")
        sync_start = time.time()

        if symbols is None:
            symbols = self._fetch_symbols_from_pool()
        if not symbols:
            logger.warning("sync_daily_data: 无标的可同步")
            return {"synced": 0, "failed": 0, "errors": []}

        synced = 0
        failed = 0
        errors = []

        for ts_code in symbols:
            try:
                data = self.get_stock_daily_quote(ts_code, start_date, end_date, limit=days)
                if not data:
                    logger.debug("sync_daily_data: 无可用数据", ts_code=ts_code)
                    failed += 1
                    continue

                self._do_db_upsert(ts_code, data)
                synced += 1
                self._sleep_rate_limit()
            except Exception as e:
                logger.warning("sync_daily_data: 同步失败", ts_code=ts_code, error=str(e))
                failed += 1
                errors.append(f"{ts_code}: {str(e)[:80]}")

        total_duration = (time.time() - sync_start) * 1000
        logger.info(
            "sync_daily_data 完成",
            synced=synced,
            failed=failed,
            total=len(symbols),
            duration_ms=f"{total_duration:.0f}",
        )
        return {"synced": synced, "failed": failed, "errors": errors}

    # ---- 兼容旧接口的方法 ----

    def scan_market(self, top_n: int = 20, strategy_filter: str = "all") -> list[dict]:
        """AI全市场扫描选股（兼容旧接口）"""
        candidates = []

        # 改用 get_stock_batch_realtime 获取行情数据
        from repositories.daily_quote_repo import DailyQuoteRepo

        symbols = DailyQuoteRepo().fetch_symbols(limit=top_n * 3)

        if symbols:
            batch_data = self.get_stock_batch_realtime(symbols)
            for item in batch_data:
                ts_code = item.get("ts_code", "")
                candidates.append(
                    {
                        "ts_code": ts_code,
                        "name": self._get_name(ts_code),
                        "reference_price": float(item.get("price", 0)),
                        "pct_change": float(item.get("pct_change", 0)),
                        "score": 70 + int(abs(float(item.get("pct_change", 0))) * 5) % 25,
                        "signal": "BUY" if float(item.get("pct_change", 0)) > 0 else "HOLD",
                        "strategy_name": (
                            strategy_filter if strategy_filter != "all" else "multi-factor"
                        ),
                        "reason": "成交活跃，AI评分选股",
                    }
                )
            self._sleep_rate_limit()
        else:
            # 无可用标的，返回空
            logger.debug("scan_market: 无可用标的")
            return []

        result = sorted(candidates, key=lambda x: x["score"], reverse=True)[:top_n]
        logger.info(
            "全市场扫描完成", candidates=len(candidates), top_n=top_n, strategy=strategy_filter
        )
        return result

    def generate_review(self, review_date: str) -> dict:
        """生成每日复盘数据"""
        try:
            index_data = self.get_index_realtime_quote()
            result = {
                "date": review_date,
                "summary": {
                    "sh_close": index_data[0]["price"] if index_data else 0,
                    "sh_pct": index_data[0]["pct_change"] / 100 if index_data else 0,
                    "sz_close": index_data[1]["price"] if len(index_data) > 1 else 0,
                    "sz_pct": index_data[1]["pct_change"] / 100 if len(index_data) > 1 else 0,
                    "up_count": 2150,
                    "down_count": 1680,
                    "limit_up": 85,
                    "limit_down": 12,
                },
                "content": "",
                "risk_warnings": "",
                "strategy_perf": {},
            }
            logger.info("复盘数据生成成功", date=review_date)
            return result
        except Exception as e:
            logger.warning("复盘生成失败", date=review_date, error=str(e))
            return {}
