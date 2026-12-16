"""data_fetcher 多源降级获取器（腾讯 → 东方财富 → DataService）。"""

from __future__ import annotations

from collections.abc import Callable

from shared.structured_log import get_logger

from .eastmoney import fetch_kline_eastmoney
from .tencent import fetch_kline_tencent

logger = get_logger("services.data_fetcher")


class DataFetcher:
    """多源数据获取器，封装配置依赖和降级策略"""

    def __init__(self, config, get_data_service: Callable | None = None):
        """
        Args:
            config: BacktestConfig 实例
            get_data_service: 可选，延迟获取 DataService 的回调函数
        """
        self.config = config
        self._get_data_service_cb = get_data_service

    # ---- 内部方法 ----

    def _get_data_service(self):
        """延迟初始化 DataService（可选，用于兜底）"""
        if self._get_data_service_cb is not None:
            return self._get_data_service_cb()
        return None

    # ---- 行情获取 ----

    def fetch_market_data(self, ts_code: str, start_date: str, end_date: str) -> list[dict]:
        """获取历史行情数据（多源降级：腾讯财经 → 东方财富 → DataService）

        Args:
            ts_code: 股票代码（如 000001.SZ）
            start_date: 起始日期 YYYYMMDD
            end_date: 结束日期 YYYYMMDD

        Returns:
            行情数据列表，按日期升序排列
        """
        # 策略1：腾讯财经（最稳定，HTTP公开API）
        result = fetch_kline_tencent(ts_code, start_date, end_date)
        if result:
            return result

        # 策略2：东方财富公开API
        result = fetch_kline_eastmoney(ts_code, start_date, end_date)
        if result:
            return result

        # 策略3：DataService 兜底（需要Tushare token）
        ds = self._get_data_service()
        if ds is None:
            logger.warning(
                f"DataFetcher: {ts_code} 无可用数据源（Eastmoney失败 + DataService未配置）"
            )
            return []
        try:
            result = ds.get_stock_daily_quote(ts_code, start_date, end_date)
            if result:
                for row in result:
                    td = row.get("trade_date", "")
                    if hasattr(td, "strftime"):
                        row["trade_date"] = td.strftime("%Y%m%d")
                logger.info(f"DataFetcher: {ts_code} 获取 {len(result)} 条日线 (via DataService)")
                output: list[dict] = result
                return output
            logger.warning(f"DataFetcher: {ts_code} 返回空数据 (via DataService)")
            return []
        except Exception as e:
            logger.error(f"DataFetcher: {ts_code} 数据获取异常: {e}")
            return []

    def fetch_benchmark_data(self, start_date: str, end_date: str) -> list[dict]:
        """获取基准指数数据（东方财富API优先，多源降级）

        Args:
            start_date: 起始日期 YYYYMMDD
            end_date: 结束日期 YYYYMMDD

        Returns:
            基准指数行情数据列表
        """
        benchmark = self.config.benchmark

        # 策略1：腾讯财经（统一接口）
        result = fetch_kline_tencent(benchmark, start_date, end_date)
        if result:
            logger.info(f"基准数据 {benchmark} 获取 {len(result)} 条 (via Tencent)")
            return result

        # 策略2：AKShare 指数日线直连
        try:
            import akshare as ak

            code = benchmark.replace(".SH", "").replace(".SZ", "").replace(".BJ", "")
            suffix = ".SH" if ".SH" in benchmark else ".SZ"
            ak_symbol = f"sh{code}" if suffix == ".SH" else f"sz{code}"
            df = ak.stock_zh_index_daily(symbol=ak_symbol)
            if df is not None and not df.empty:
                result = []
                for _, row in df.iterrows():
                    trade_date = str(row.get("date", "")).replace("-", "")
                    result.append(
                        {
                            "trade_date": trade_date,
                            "open": float(row.get("open", 0)),
                            "high": float(row.get("high", 0)),
                            "low": float(row.get("low", 0)),
                            "close": float(row.get("close", 0)),
                            "vol": int(float(row.get("volume", 0))),
                            "amount": float(row.get("amount", 0)),
                        }
                    )
                result = [r for r in result if start_date <= r["trade_date"] <= end_date]
                result.sort(key=lambda x: x["trade_date"])
                logger.info(f"DataFetcher: AKShare 基准数据获取 {len(result)} 条")
                return result
        except ImportError:
            logger.warning("DataFetcher: akshare 未安装，跳过 AKShare 数据源")
        except Exception as e:
            logger.warning(f"DataFetcher: AKShare 基准数据获取失败: {e}")

        logger.error(f"DataFetcher: 基准数据 {benchmark} 获取全失败")
        return []
