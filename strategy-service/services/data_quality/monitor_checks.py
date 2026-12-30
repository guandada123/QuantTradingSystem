"""数据质量监控器检查 mixin：缺失/异常值检查、汇总评分与后台循环。"""

import asyncio
import logging
from datetime import datetime, timedelta
from statistics import median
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

    # ── 日级横截面体检（2026-12-30，disc-20261224-01）──────────────────────
    # 病根：逐行单位校验 + 单序列 Z-score 抓不到「整批数据性质变了」（换源日量能
    # 100× 跳变、批量缺数、OHLC 自相矛盾）。本项对比「最新交易日横截面」与「前一日 /
    # 近 20 日基线」，阈值：volume_ratio 较前日中位数 warn≥2.5×/fail≥4.0× 且超
    # 20 日基线 ≥2×/≥3×；amount_zero_ratio 跳增 ≥20pp；coverage<0.95；ohlc_bad>0。
    @staticmethod
    def evaluate_cross_section(rows: list[dict] | None) -> dict:
        """纯函数：输入日线横截面行（code/trade_date/open/high/low/close/volume/amount）。"""
        base = {
            "type": "cross_section",
            "source": "daily_quote",
            "passed": True,
            "level": "pass",
            "deduction": 0,
            "status": "ok",
            "reasons": [],
        }
        if not rows:
            base.update(status="skipped", reason="横截面样本不可用（不扣分，不假装通过数据质量）")
            return base
        by_date: dict[str, list[dict]] = {}
        for r in rows:
            d = str(r.get("trade_date") or "")
            if not d:
                continue
            by_date.setdefault(d, []).append(r)
        dates = sorted(by_date)
        if len(dates) < 2:
            base.update(status="skipped", reason="交易日不足 2 天，无法做横截面对比")
            return base
        cur_d, prev_d = dates[-1], dates[-2]
        cur, prev = by_date[cur_d], by_date[prev_d]
        prior_dates = dates[:-1][-20:]

        def med_vol(rows_: list[dict]) -> float | None:
            vols = [
                float(r["volume"])
                for r in rows_
                if r.get("volume") is not None and float(r["volume"]) > 0
            ]
            return float(median(vols)) if vols else None

        cur_med, prev_med = med_vol(cur), med_vol(prev)
        prior_meds = [m for m in (med_vol(by_date[d]) for d in prior_dates) if m]
        baseline_med = float(median(prior_meds)) if prior_meds else None
        volume_ratio = (cur_med / prev_med) if (cur_med and prev_med) else None
        baseline_ratio = (cur_med / baseline_med) if (cur_med and baseline_med) else None

        def zero_ratio(rows_: list[dict]) -> float:
            if not rows_:
                return 0.0
            bad = sum(1 for r in rows_ if r.get("amount") is None or float(r["amount"]) <= 0)
            return bad / len(rows_)

        cur_zero, prev_zero = zero_ratio(cur), zero_ratio(prev)
        zero_jump = cur_zero - prev_zero

        counts = [len(by_date[d]) for d in prior_dates]
        coverage = (len(cur) / float(median(counts))) if counts and median(counts) > 0 else None

        ohlc_bad = 0
        for r in cur:
            try:
                o, h, low_, c = (float(r[k]) for k in ("open", "high", "low", "close"))
            except (KeyError, TypeError, ValueError):
                ohlc_bad += 1
                continue
            if h < low_ or h < max(o, c) or low_ > min(o, c):
                ohlc_bad += 1

        level = "pass"
        reasons: list[str] = []
        if volume_ratio is not None and baseline_ratio is not None:
            if volume_ratio >= 4.0 and baseline_ratio >= 3.0:
                level = "fail"
                reasons.append(
                    f"volume_ratio={volume_ratio:.2f}× 且超 20 日基线 {baseline_ratio:.2f}×（疑似换源/量纲混用）"
                )
            elif volume_ratio >= 2.5 and baseline_ratio >= 2.0 and level != "fail":
                level = "warn"
                reasons.append(
                    f"volume_ratio={volume_ratio:.2f}×（超 20 日基线 {baseline_ratio:.2f}×）"
                )
        if zero_jump >= 0.20:
            level = "fail"
            reasons.append(
                f"amount_zero_ratio 跳增 {zero_jump * 100:.0f}pp（{prev_zero:.0%}→{cur_zero:.0%}）"
            )
        if coverage is not None and coverage < 0.95:
            level = "fail"
            reasons.append(
                f"coverage={coverage:.2f} < 0.95（当日 {len(cur)} 行，基线中位 {median(counts):.0f} 行）"
            )
        if ohlc_bad > 0:
            level = "fail"
            reasons.append(f"ohlc_bad={ohlc_bad} 行（high/low/open/close 自相矛盾）")

        deduction = 20 if level == "fail" else (10 if level == "warn" else 0)
        base.update(
            passed=(level == "pass"),
            level=level,
            deduction=deduction,
            status=level,
            reasons=reasons,
            current_date=cur_d,
            previous_date=prev_d,
            volume_ratio=round(volume_ratio, 3) if volume_ratio is not None else None,
            baseline_volume_ratio=round(baseline_ratio, 3) if baseline_ratio is not None else None,
            amount_zero_ratio=round(cur_zero, 4),
            amount_zero_ratio_prev=round(prev_zero, 4),
            amount_zero_jump_pp=round(zero_jump * 100, 1),
            coverage=round(coverage, 4) if coverage is not None else None,
            ohlc_bad=ohlc_bad,
        )
        return base

    def _default_cross_section_rows(self) -> list[dict] | None:
        """从 daily_quote 取近 25 个交易日横截面；库不可用返回 None（不阻塞 run_check）。"""
        try:
            from models.database import get_db_session
            from sqlalchemy import text

            with get_db_session() as db:
                rs = db.execute(
                    text(
                        "SELECT ts_code, trade_date, open, high, low, close, volume, amount "
                        "FROM daily_quote WHERE trade_date IN ("
                        "SELECT DISTINCT trade_date FROM daily_quote ORDER BY trade_date DESC LIMIT 25)"
                    )
                ).fetchall()
            return [
                {
                    "code": r[0],
                    "trade_date": str(r[1]),
                    "open": r[2],
                    "high": r[3],
                    "low": r[4],
                    "close": r[5],
                    "volume": r[6],
                    "amount": r[7],
                }
                for r in rs
            ]
        except Exception as e:  # noqa: BLE001 - 探测失败不拖垮巡检，按 skipped 处理
            logger.warning(f"数据质量: 横截面样本读取失败（按 skipped 处理）: {e}")
            return None

    async def check_cross_section(self) -> dict:
        provider = getattr(self, "cross_section_provider", None)
        rows = None
        try:
            if provider is not None:
                rows = provider()
            elif getattr(self, "enable_cross_section_db", True):
                rows = await asyncio.to_thread(self._default_cross_section_rows)
        except Exception as e:  # noqa: BLE001
            logger.warning(f"数据质量: 横截面样本获取异常（按 skipped 处理）: {e}")
            rows = None
        res = self.evaluate_cross_section(rows)
        if res["level"] in ("warn", "fail"):
            for reason in res["reasons"]:
                data_anomaly_count.labels(
                    data_source="daily_quote", anomaly_type="cross_section"
                ).inc()
            logger.warning(f"数据质量: 日级横截面体检 {res['level']}：{'；'.join(res['reasons'])}")
        return res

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

        # 3. 日级横截面体检（volume_ratio / amount_zero / coverage / ohlc_bad）
        cs = await self.check_cross_section()
        results["checks"].append(cs)
        results["cross_section"] = {
            k: cs.get(k)
            for k in (
                "level",
                "status",
                "reasons",
                "volume_ratio",
                "baseline_volume_ratio",
                "amount_zero_ratio",
                "amount_zero_ratio_prev",
                "coverage",
                "ohlc_bad",
            )
        }
        if cs.get("deduction"):
            results["overall_score"] -= int(cs["deduction"])

        # 4. 更新综合质量评分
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
