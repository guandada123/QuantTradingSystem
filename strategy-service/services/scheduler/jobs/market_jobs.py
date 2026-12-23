"""定时任务 — 市场类：智能选股扫描 / 大盘快照。"""

import time

from sqlalchemy import text

from shared.structured_log import get_logger

logger = get_logger("services.scheduler.jobs")


async def market_scan():
    """智能选股扫描：从股票池筛选当日标的（v1.1 修复AIScanEngine不存在的问题）"""
    t0 = time.monotonic()
    logger.info("[定时任务] 执行智能选股扫描")
    try:
        from core.config import settings

        from services.ai_scheduler import AIModelScheduler, TaskComplexity, TaskType
        from services.data_service import DataService

        ds = DataService(tushare_token=settings.TUSHARE_TOKEN or None)

        # 获取候选池
        candidates = ds.get_stock_pool(limit=100) if hasattr(ds, "get_stock_pool") else []
        candidates_count = len(candidates)
        if not candidates:
            duration_ms = (time.monotonic() - t0) * 1000
            logger.info(
                "[定时任务] 智能选股跳过：候选池为空",
                duration_ms=round(duration_ms, 1),
            )
            return

        # 使用 AIModelScheduler 进行选股分析
        budget = getattr(settings, "AI_BUDGET_TOTAL", 500)
        scheduler = AIModelScheduler(total_budget=budget)
        selected_model = scheduler.select_model(
            TaskType.STOCK_SELECTION, TaskComplexity.MEDIUM_HIGH
        )
        logger.info(
            "[定时任务] 智能选股使用模型",
            model=selected_model,
            candidate_count=candidates_count,
        )

        # 执行选股分析
        from services.ai_client import AIClient, ModelProvider

        # 2026-12-22: 走 OpenCode Go 订阅额度（此前用 DeepSeek 付费 key，实测余额 ¥15.66）
        api_key = settings.OPENCODE_GO_API_KEY
        if api_key:
            client = AIClient(api_keys={ModelProvider.OPENCODE_GO: api_key})
            # 构建扫描prompt — v1.3 批量查询技术指标（修复循环内反复开DB）
            candidates_text_parts = []
            try:
                codes_list = [c.get("ts_code", "") for c in candidates[:20] if c.get("ts_code")]
                if codes_list:
                    from models.database import get_db_session

                    placeholders = ",".join([f":c{i}" for i in range(len(codes_list))])
                    with get_db_session() as db:
                        # 批量查询：一次性获取所有股票的 MA20/RSI/换手率（最新一条）
                        rows = db.execute(
                            text(f"""SELECT DISTINCT ON (ts_code) ts_code, ma20, rsi14, turnover_ratio
                                FROM daily_quote
                                WHERE ts_code IN ({placeholders})
                                ORDER BY ts_code, trade_date DESC"""),  # noqa: S608 — safe: {placeholders} are :cN bind params
                            {f"c{i}": code for i, code in enumerate(codes_list)},
                        ).fetchall()
                    # 建立代码→指标映射
                    indicator_map: dict[str, tuple] = {}
                    for row in rows:
                        indicator_map[row[0]] = (row[1], row[2], row[3])

                    for c in candidates[:20]:
                        ts_code = c.get("ts_code", "")
                        name = c.get("name", "")
                        close = c.get("close", 0)
                        ind = indicator_map.get(ts_code)
                        if ind:
                            ma20_val = f"{float(ind[0]):.2f}" if ind[0] else "N/A"
                            rsi_val = f"{float(ind[1]):.0f}" if ind[1] else "N/A"
                            turnover_val = f"{float(ind[2]):.1f}%" if ind[2] else "N/A"
                        else:
                            ma20_val = rsi_val = turnover_val = "N/A"
                        candidates_text_parts.append(
                            f"- {ts_code} {name}: 现价{close:.2f} MA20={ma20_val} RSI={rsi_val} 换手={turnover_val}"
                        )
            except Exception:
                candidates_text_parts = [
                    f"- {c.get('ts_code', '未知')} {c.get('name', '')}: 现价{c.get('close', 0):.2f}"
                    for c in candidates[:20]
                ]
            candidates_text = "\n".join(candidates_text_parts)
            system_prompt = "你是一位量化选股分析师。请基于提供的技术指标从候选池中筛选出当日最有潜力的标的。优先考虑：MA20 附近企稳 + RSI 不超买（<70）+ 换手率活跃。"
            user_message = f"候选池（含技术指标）：\n{candidates_text}\n\n请选出TOP3并给出理由。"

            ai_t0 = time.monotonic()
            result = client.call_sync(
                provider=ModelProvider.OPENCODE_GO,
                model_name=settings.OPENCODE_GO_MODEL,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_message},
                ],
                temperature=0.3,
                max_tokens=2048,
            )
            ai_duration = (time.monotonic() - ai_t0) * 1000

            duration_ms = (time.monotonic() - t0) * 1000
            if result.success:
                logger.info(
                    "[定时任务] 智能选股AI完成",
                    chars=len(result.content),
                    ai_duration_ms=round(ai_duration, 1),
                    candidate_count=candidates_count,
                    duration_ms=round(duration_ms, 1),
                )
            else:
                logger.warning(
                    "[定时任务] 智能选股AI调用失败，准备降级",
                    error=result.error,
                    ai_duration_ms=round(ai_duration, 1),
                    fallback="stock_insight_engine",
                    duration_ms=round(duration_ms, 1),
                )
        else:
            logger.warning(
                "[定时任务] 智能选股跳过：OPENCODE_GO_API_KEY未配置",
                candidate_count=candidates_count,
            )

    except Exception as e:
        logger.warning(
            "[定时任务] 智能选股AI异常，尝试降级引擎",
            error=str(e),
            fallback="stock_insight_engine",
        )
        try:
            from services.data_service import DataService  # noqa: F811
            from services.stock_insight_engine import StockInsightEngine

            ds_fallback = DataService()
            engine = StockInsightEngine(data_service=ds_fallback)
            results = engine.scan(candidates) if hasattr(engine, "scan") else []
            duration_ms = (time.monotonic() - t0) * 1000
            logger.info(
                "[定时任务] 智能选股降级完成",
                result_count=len(results),
                fallback="stock_insight_engine",
                duration_ms=round(duration_ms, 1),
            )
        except ImportError:
            duration_ms = (time.monotonic() - t0) * 1000
            logger.info(
                "[定时任务] 智能选股跳过(AI引擎未就绪)",
                candidate_count=candidates_count,
                duration_ms=round(duration_ms, 1),
            )
        except Exception as scan_e:
            duration_ms = (time.monotonic() - t0) * 1000
            logger.warning(
                "[定时任务] AI扫描出错(非致命)",
                error=str(scan_e),
                candidate_count=candidates_count,
                duration_ms=round(duration_ms, 1),
            )


async def market_snapshot():
    """大盘快照：记录指数行情到时间序列

    2026-09-01 run#59：本作业原为无条件 30 分钟间隔，24/7 不间断执行。
    实测每天 48 次里约 40 次落在非交易时段 —— 收盘后指数价格是静态的，
    这些快照是纯重复数据，却仍会：
      · 每次白等降级链约 20 秒（akshare 网络失败）；
      · 抢占 Tushare ``index_daily`` 每日 5 次的配额，导致真正盘中反而拿不到。
    故在此加交易时段守卫（见 shared/trading_calendar.py）。
    """
    # 守卫放在任何网络调用之前，才能真正省下耗时与配额
    from shared.trading_calendar import is_trading_time

    if not is_trading_time():
        logger.info("[定时任务] 大盘快照跳过（非交易时段）", skipped=True)
        return

    t0 = time.monotonic()
    logger.info("[定时任务] 大盘快照")
    try:
        from datetime import datetime

        from core.config import settings
        from models.database import get_db_session

        from services.data_service import DataService

        ds = DataService(tushare_token=settings.TUSHARE_TOKEN or None)
        indices = ds.get_index_realtime_quote() if hasattr(ds, "get_index_realtime_quote") else []

        # 写入时间序列
        try:
            ts = datetime.now()
            written = 0
            with get_db_session() as db:
                for idx in indices:
                    code = idx.get("code", "")
                    db.execute(
                        text(
                            "INSERT INTO index_snapshots (ts_code, price, pct_change, volume, recorded_at) "
                            "VALUES (:code, :price, :pct, :vol, :ts)"
                        ),
                        {
                            "code": code,
                            "price": idx.get("price", 0),
                            "pct": idx.get("pct_change", 0),
                            "vol": idx.get("volume", 0),
                            "ts": ts,
                        },
                    )
                    written += 1
                db.commit()
            duration_ms = (time.monotonic() - t0) * 1000
            logger.info(
                "[定时任务] 大盘快照完成",
                index_count=written,
                duration_ms=round(duration_ms, 1),
            )
        except Exception as db_e:
            logger.warning(
                "[定时任务] 大盘快照 DB写入失败（非致命）",
                error=str(db_e),
                index_count=len(indices),
            )

    except Exception as e:
        duration_ms = (time.monotonic() - t0) * 1000
        logger.error(
            "[定时任务] 大盘快照失败",
            error=str(e),
            duration_ms=round(duration_ms, 1),
        )
