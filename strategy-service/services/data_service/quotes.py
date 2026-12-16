"""DataService 行情 mixin：代理行情、通用降级链与熔断、指数/日线/基本面。"""

import time
from datetime import datetime
from typing import Any

from services.data_models import (
    FALLBACK_SOURCES,
    INDEX_CODE_MAP,
    TENCENT_CODE_MAP,
    normalize_date_range,
)
from services.price_sanity import screen_bars
from shared.quote_provider.base import is_rate_limit_error, is_systemic_error
from shared.quote_provider.tencent_quote import fetch_fundamental
from shared.structured_log import get_logger

from .contracts import _DataServiceContract
from .helpers import _close_is_usable
from .state import (
    _METHOD_COOLDOWN,
    _METHOD_FAILURES,
    COOLDOWN_MAX_SECONDS,
    PROGRAMMING_ERRORS,
    SOURCE_COOLDOWN_SECONDS,
    SYSTEMIC_FAILURE_THRESHOLD,
)

logger = get_logger("services.data_service")


class _QuotesMixin(_DataServiceContract):
    """行情代理、通用降级链与熔断、指数/日线/基本面"""

    # ---- QuoteProvider 代理方法 ----

    def get_stock_realtime_quote(self, ts_code: str) -> dict[str, Any]:
        """获取单只股票最新行情"""
        try:
            result: dict[str, Any] = self._factory.default.get_realtime_quote(ts_code)
            logger.debug("获取个股行情", ts_code=ts_code, has_data=bool(result))
            return result
        except Exception as e:
            logger.error("获取个股行情失败", ts_code=ts_code, error=str(e))
            return self._empty_quote(ts_code)

    def get_stock_batch_realtime(self, ts_codes: list[str]) -> list[dict]:
        """批量获取多只股票行情"""
        try:
            result: list[dict[str, Any]] = self._factory.default.get_batch_realtime(ts_codes)
            logger.debug("批量获取行情", count=len(ts_codes), result_size=len(result))
            return result
        except Exception as e:
            logger.error("批量获取行情失败", count=len(ts_codes), error=str(e))
            return [self._empty_quote(c) for c in ts_codes]

    # ---- 通用降级链 ----

    def _call_provider_with_fallback(self, method_getter, validator, *args, **kwargs):
        """通用降级链封装：按顺序调用数据源直至成功

        Args:
            method_getter: provider → callable 的方法获取函数
            validator: (result) → bool，判断结果是否有效
            *args, **kwargs: 传递给 provider 方法的参数

        2026-09-01 补充：命中限频/网络类系统性错误的 (数据源, 方法) 进入冷却期，
        冷却期内直接跳过，避免批量任务对同一故障源做数千次无效重试。
        冷却表为模块级，进程内跨 DataService 实例共享。
        """
        default_source = self._factory.default_source
        ordered_sources = [default_source] + [s for s in FALLBACK_SOURCES if s != default_source]
        start_ts = time.perf_counter()  # 单调时钟：wall clock 被 NTP 回拨时会出现负耗时
        chain_sources = []

        for source in ordered_sources:
            method_name = "unknown"
            key = f"{source}:{method_name}"
            try:
                provider = self._factory.get_provider(source)
                if provider is None:
                    continue
                method = method_getter(provider)
                # 2026-10-23：方法无 __name__（partial/lambda/MagicMock）时退化为 provider 级键，
                # 避免所有方法共享 "unknown" 导致一处限频就把整条链冷却。
                method_name = (
                    getattr(method, "__name__", None) or f"provider:{type(provider).__name__}"
                )
                key = f"{source}:{method_name}"
                # 冷却：跳过仍在冷却期的 (数据源, 方法)
                if self._in_cooldown(key):
                    chain_sources.append(f"{source}(COOLDOWN)")
                    continue
                result = method(*args, **kwargs)
                if result and validator(result):
                    self._note_success(key)
                    latency = (time.perf_counter() - start_ts) * 1000
                    chain_sources.append(source)
                    logger.info(
                        "降级链调用成功",
                        chain="→".join(chain_sources),
                        latency_ms=f"{latency:.0f}",
                        result_size=len(result) if isinstance(result, list) else 1,
                    )
                    return result
            except PROGRAMMING_ERRORS as e:
                # 代码缺陷，不是数据源故障：上抛，不参与降级与冷却计数。
                # 上层（API）会记录 ERROR 并返回 5xx，堆栈可定位到具体行。
                chain_sources.append(f"{source}(BUG)")
                logger.error(
                    "降级链遇到编程错误（非数据源故障，已上抛）",
                    source=source,
                    method=method_name,
                    error_type=type(e).__name__,
                    error=str(e),
                    chain="→".join(chain_sources),
                )
                raise
            except Exception as e:
                chain_sources.append(f"{source}(FAIL)")
                logger.warning("降级链: %s.%s 调用失败", source, method_name, error=str(e))
                self._note_failure(key, source, method_name, e)

        return None

    # ---- 熔断辅助（模块级冷却，跨实例共享）----

    def _is_rate_limit_error(self, err: Exception) -> bool:
        """判断异常是否为数据源限频（而非网络/数据错误）"""
        return is_rate_limit_error(err)

    @staticmethod
    def _in_cooldown(key: str) -> bool:
        return time.time() < _METHOD_COOLDOWN.get(key, 0.0)

    @staticmethod
    def _note_success(key: str):
        """调用成功：清空该 (数据源, 方法) 的连续失败计数"""
        _METHOD_FAILURES.pop(key, None)

    def _note_failure(self, key: str, source: str, method_name: str, err: Exception):
        """记录一次失败；系统性错误达到阈值后将该 (数据源, 方法) 置入冷却期

        · 限频：命中即熔断（v1 已实证有效：4494 → 48 次）
        · 网络：需连续 SYSTEMIC_FAILURE_THRESHOLD 次，避免单次抖动误伤
        · 非系统性错误（业务性）：打断连续计数，不冷却
        · 反复失败按指数退避拉长冷却，上限 COOLDOWN_MAX_SECONDS
        """
        if not is_systemic_error(err):
            _METHOD_FAILURES.pop(key, None)
            return

        rate_limited = is_rate_limit_error(err)
        failures = _METHOD_FAILURES.get(key, 0) + 1
        _METHOD_FAILURES[key] = failures

        if rate_limited or failures >= SYSTEMIC_FAILURE_THRESHOLD:
            # failures=1(限频) → 300s；2 → 600s；3 → 1200s … 上限 6h
            cooldown = min(
                SOURCE_COOLDOWN_SECONDS * (2 ** max(0, failures - SYSTEMIC_FAILURE_THRESHOLD)),
                COOLDOWN_MAX_SECONDS,
            )
            _METHOD_COOLDOWN[key] = time.time() + cooldown
            logger.warning(
                "降级链熔断",
                source=source,
                method=method_name,
                reason="rate_limit" if rate_limited else "connection",
                consecutive_failures=failures,
                cooldown_seconds=cooldown,
            )

    def get_index_realtime_quote(self) -> list[dict[str, Any]]:
        """获取核心指数最新行情（多数据源自动降级）"""
        default_index_codes = list(INDEX_CODE_MAP.keys())
        start_ts = time.perf_counter()  # 单调时钟：wall clock 被 NTP 回拨时会出现负耗时

        # 使用通用降级链
        result: list[dict[str, Any]] | None = self._call_provider_with_fallback(
            lambda p: p.get_index_realtime,
            lambda r: any(item.get("price", 0) > 0 for item in r),
            default_index_codes,
        )
        if result is not None:
            latency = (time.perf_counter() - start_ts) * 1000
            logger.info(
                "指数行情获取成功",
                source="provider",
                latency_ms=f"{latency:.0f}",
                count=len(result),
            )
            return result

        # 最后兜底：腾讯财经 HTTP 直连（免费、稳定、无需 Token）
        result = self._fetch_index_via_tencent(INDEX_CODE_MAP)
        if result and any(r.get("price", 0) > 0 for r in result):
            latency = (time.perf_counter() - start_ts) * 1000
            logger.info(
                "指数行情获取成功", source="tencent", latency_ms=f"{latency:.0f}", count=len(result)
            )
            return result

        # 所有源均失败，返回零值兜底
        latency = (time.perf_counter() - start_ts) * 1000
        logger.error("所有数据源获取指数行情均失败", latency_ms=f"{latency:.0f}")
        return [
            {"code": c.split(".")[0], "name": n, "price": 0.0, "pct_change": 0.0}
            for c, n in INDEX_CODE_MAP.items()
        ]

    def _fetch_index_via_tencent(self, index_map: dict) -> list[dict[str, Any]]:
        """通过腾讯财经 API 获取指数行情（免 Token，稳定可靠）"""
        codes = ",".join(TENCENT_CODE_MAP.get(c, "") for c in index_map)
        try:
            import urllib.request

            url = f"http://qt.gtimg.cn/q={codes}"
            resp = urllib.request.urlopen(url, timeout=5)
            raw = resp.read().decode("gbk", errors="replace")
            results = []
            for orig_code, name in index_map.items():
                tc = TENCENT_CODE_MAP.get(orig_code, "")
                prefix = f'v_{tc}="'
                try:
                    start = raw.index(prefix) + len(prefix)
                    end = raw.index('";', start)
                    fields = raw[start:end].split("~")
                    if len(fields) >= 6:
                        results.append(
                            {
                                "code": orig_code.split(".")[0],
                                "name": name,
                                "price": float(fields[3]) if fields[3] else 0.0,
                                "pct_change": float(fields[5]) if fields[5] else 0.0,
                                "timestamp": datetime.now().isoformat(),
                                "source": "tencent",
                            }
                        )
                        continue
                except (ValueError, IndexError):
                    logger.debug(
                        "腾讯指数字段解析异常",
                        orig_code=orig_code,
                        raw_segment=raw[start : start + 50] if "start" in dir() else "N/A",
                    )
                results.append(
                    {"code": orig_code.split(".")[0], "name": name, "price": 0.0, "pct_change": 0.0}
                )
            return results
        except Exception as e:
            logger.warning("腾讯财经指数获取失败", error=str(e))
            return []

    @staticmethod
    def _screen_quotes(
        bars: list[dict[str, Any]], ts_code: str, source: str
    ) -> list[dict[str, Any]]:
        """剔除明显坏的行情（0/负价、9999 哨兵、high<low、close 越界）。

        2026-11-26 加（disc-20261027-02）：这类数据一旦进入收益序列会把均值方差带偏，
        而且**不会报错** —— 0 元收盘价算出来是 -100%，看着像暴跌。

        两条边界：
        · 只剔 `price_sanity.bar_problems` 判定的硬问题，**不碰**单日跳变
          （新股首日/复牌不受涨跌停约束，按阈值砍会误杀真实暴跌）；
        · 校验器自身出任何异常 → **返回原数据**，不阻断取数（fail-safe）。
        """
        # 只校验「真的是 list of dict」的输入。非 list（例如上游 mock 或某种包装对象）
        # 原样返回 —— 2026-11-26 实测：MagicMock 可被迭代成**空序列**，不抛异常，
        # 于是过滤把它悄悄洗成 [] 而调用方毫无察觉（`test_sync_with_explicit_symbols`
        # 就是这么红的：synced 1 → 0）。这类失败不报错，只让数据凭空消失。
        if not isinstance(bars, list):
            return bars
        try:
            clean, dropped = screen_bars(bars)
        except Exception as e:  # 校验器坏掉不该让行情接口跟着坏
            logger.debug("行情校验异常，按原样返回", ts_code=ts_code, error=str(e))
            return bars
        if dropped:
            logger.warning(
                "剔除异常行情",
                ts_code=ts_code,
                source=source,
                dropped=len(dropped),
                kept=len(clean),
                sample=dropped[0].get("reasons"),
            )

        # ADR 007 阶段 A（2026-11-27）：close 缺失**只观测、不丢弃**。
        # price_sanity 有意放行缺字段（注释：不同数据源字段不全），但 close 是收益计算的必需项：
        # 停牌股在部分源里写作 "--"，float("--") 抛错 → 该 bar 会带着 None 进回测。
        # 生产库实测 3,315,977 行中 close 为 NULL 的 **0 行**，故先收集真实发生率，
        # 不改变任何产出。阶段 B 是否转强制，取决于这里一周内是否真的出现。
        misses = [b for b in clean if not _close_is_usable(b)]
        if misses:
            logger.warning(
                "close 缺失但被放行（ADR 007 观测态）",
                ts_code=ts_code,
                source=source,
                count=len(misses),
                sample={k: misses[0].get(k) for k in ("trade_date", "close", "pre_close")},
            )
        return clean

    def get_stock_daily_quote(
        self,
        ts_code: str,
        start_date: str | None = None,
        end_date: str | None = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        """获取日K线数据（优先DB，降级到数据源API）"""
        start_date, end_date = normalize_date_range(start_date, end_date, 365)
        start_ts = time.perf_counter()  # 单调时钟：wall clock 被 NTP 回拨时会出现负耗时

        # 优先从数据库读取
        result: list[dict[str, Any]] | None = self._db_select_daily_quote(
            ts_code, start_date, end_date
        )
        if result is not None:
            latency = (time.perf_counter() - start_ts) * 1000
            logger.info(
                "日线数据获取成功",
                ts_code=ts_code,
                source="db",
                count=len(result),
                latency_ms=f"{latency:.0f}",
            )
            return self._screen_quotes(result, ts_code, "db")

        # 多数据源降级链
        result = self._call_provider_with_fallback(
            lambda p: p.get_daily_kline,
            lambda r: len(r) > 0,
            ts_code,
            start_date,
            end_date,
            limit,
        )
        if result is not None:
            latency = (time.perf_counter() - start_ts) * 1000
            logger.info(
                "日线数据获取成功",
                ts_code=ts_code,
                source="provider",
                count=len(result),
                latency_ms=f"{latency:.0f}",
            )
            return self._screen_quotes(result, ts_code, "provider")

        latency = (time.perf_counter() - start_ts) * 1000
        logger.error("所有数据源获取日线均失败", ts_code=ts_code, latency_ms=f"{latency:.0f}")
        return []

    def _db_select_daily_quote(self, ts_code: str, start_date: str, end_date: str):
        """从数据库查询日线数据"""
        from repositories.daily_quote_repo import DailyQuoteRepo

        try:
            sql_start = f"{start_date[:4]}-{start_date[4:6]}-{start_date[6:8]}"
            sql_end = f"{end_date[:4]}-{end_date[4:6]}-{end_date[6:8]}"
            return DailyQuoteRepo().select_daily_quote(ts_code, sql_start, sql_end)
        except Exception as e:
            logger.debug("DB查询失败，降级到数据源", ts_code=ts_code, error=str(e))
        return None

    def get_stock_fundamental(self, ts_code: str) -> dict[str, Any]:
        """获取基本面数据（provider 降级链 + 腾讯兜底）

        2026-10-23 修复：此前只调 ``self._factory.default``，无降级。实测
        Tushare ``daily_basic`` 在 2000 积分档限流至 1 次/小时、AKShare 已移除对应
        接口，两条路径都会失败并被 except 吞掉 → 该接口长期静默返回空。
        现改为走降级链，末端接腾讯行情（免鉴权、无限频）。
        """
        try:
            result: dict[str, Any] = self._call_provider_with_fallback(
                lambda p: p.get_fundamental,
                lambda r: bool(r),
                ts_code,
            )
            if result:
                logger.debug("获取基本面数据", ts_code=ts_code, source="provider-chain")
                return result
        except Exception:
            logger.debug("get_stock_fundamental: provider 降级链异常", ts_code=ts_code)

        fallback = fetch_fundamental(ts_code)
        if fallback:
            logger.info("基本面数据走腾讯兜底", ts_code=ts_code)
            return fallback

        logger.warning("get_stock_fundamental: 全部数据源失败", ts_code=ts_code)
        return {}
