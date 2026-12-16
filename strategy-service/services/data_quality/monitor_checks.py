"""数据质量监控器检查 mixin：缺失/异常值检查、汇总评分与后台循环。"""

import asyncio
import logging
from datetime import datetime, timedelta
from typing import Any

from .contracts import _DataQualityMonitorContract
from .metrics import data_anomaly_count, data_gap_count, data_quality_score

logger = logging.getLogger("data-quality")


class _MonitorChecksMixin(_DataQualityMonitorContract):
    """缺失/异常值检查、汇总评分与后台循环"""

    async def check_gaps(self, source: str, symbol: str, timestamps: list[datetime]) -> int:
        """检查数据时间序列是否有缺失（数据间隔）"""
        if len(timestamps) < 2:
            return 0

        gaps = 0
        expected_interval = timedelta(minutes=1)  # 预期1分钟间隔

        for i in range(1, len(timestamps)):
            actual_interval = timestamps[i] - timestamps[i - 1]
            if actual_interval > expected_interval * 3:  # 超过3倍预期间隔算缺失
                gaps += 1

        data_gap_count.labels(data_source=source, symbol=symbol).set(gaps)
        return gaps

    async def check_anomalies(
        self, source: str, values: list[float], threshold: float = 3.0
    ) -> int:
        """检查异常值（Z-score 方法）"""
        if len(values) < 10:
            return 0

        import statistics

        mean = statistics.mean(values)
        stdev = statistics.stdev(values) if len(values) > 1 else 0

        if stdev == 0:
            return 0

        anomalies = 0
        for v in values:
            z_score = abs((v - mean) / stdev)
            if z_score > threshold:
                anomalies += 1
                data_anomaly_count.labels(data_source=source, anomaly_type="zscore").inc()

        # 额外检查：负价格 / 超大波动
        for v in values:
            if v < 0:
                data_anomaly_count.labels(data_source=source, anomaly_type="negative_price").inc()
                anomalies += 1
            if v > 100000:  # 价格超过10万
                data_anomaly_count.labels(data_source=source, anomaly_type="extreme_value").inc()
                anomalies += 1

        return anomalies

    async def run_check(self) -> dict:
        """运行全部数据质量检查"""
        results: dict[str, Any] = {
            "timestamp": self._now().isoformat(),
            "trading_day": self.is_trading_day(),
            "trading_hours": self.is_trading_hours(),
            "checks": [],
            "overall_score": 100,
        }

        # 1. 检查数据源在线状态
        for source in ["akshare", "tushare"]:
            online = await self.check_data_source_online(source)
            results["checks"].append(
                {
                    "type": "source_online",
                    "source": source,
                    "online": online,
                    "passed": online,
                }
            )
            if not online:
                results["overall_score"] -= 10

        # 2. 检查数据新鲜度
        for rule in self.rules:
            is_fresh, delay = await self.check_freshness(rule)
            # 2026-09-01 修复：此前该项**没有 passed 键**，而下方统计用
            # c.get('passed', True) → 键缺失即默认「通过」，于是出现
            # 「评分 55/100 却报 通过 7/7」的自相矛盾日志（实测 24h 内 295 次检查
            # 有 251 次如此，占比 85%）。passed 语义固定为「是否触发扣分」，
            # 保证 评分=100 ⟺ 通过 N/N，两者不再各说各话。
            penalised = not is_fresh and delay > 3600  # 超过1小时未更新
            results["checks"].append(
                {
                    "type": "freshness",
                    "source": rule.source,
                    "fresh": is_fresh,
                    "delay_seconds": delay,
                    "max_allowed_minutes": rule.max_freshness_minutes,
                    "passed": not penalised,
                }
            )
            if penalised:
                results["overall_score"] -= 15

        # 3. 更新综合质量评分
        results["overall_score"] = max(0, min(100, results["overall_score"]))
        for rule in self.rules:
            data_quality_score.labels(data_source=rule.source).set(results["overall_score"])

        # 统计改为「键缺失即不算通过」（fail-safe）：一个报不出状态的检查项，
        # 不应该被静默认定为通过 —— 那正是本次假通过的根因。
        passed_n = sum(1 for c in results["checks"] if c.get("passed") is True)
        total_n = len(results["checks"])
        failed = [c for c in results["checks"] if c.get("passed") is not True]
        failed_desc = ", ".join(f"{c.get('type')}:{c.get('source')}" for c in failed)
        self.last_check_time = self._now()
        logger.info(
            f"数据质量检查完成 | 评分: {results['overall_score']}/100 | "
            f"交易日: {results['trading_day']} | 通过: {passed_n}/{total_n}"
            + (f" | 不通过: {failed_desc}" if failed_desc else "")
        )

        return results

    async def run_loop(self, interval: int = 300):
        """后台定时运行数据质量检查"""
        logger.info(f"[DataQuality] 启动数据质量监控（间隔 {interval}s）")
        while True:
            try:
                await self.run_check()
            except Exception as e:
                logger.error(f"[DataQuality] 检查失败: {e}")
            await asyncio.sleep(interval)
