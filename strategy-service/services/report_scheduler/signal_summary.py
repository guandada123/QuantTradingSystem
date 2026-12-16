"""报告调度 — 每日信号汇总任务。"""

from models.database import get_db_session
from sqlalchemy import text

from shared.logging_config import get_logger

logger = get_logger("services.report_scheduler")


async def _job_daily_signal_summary():
    """每日信号汇总：统计当日信号 + 回看昨日信号命中率，推送飞书"""
    logger.info("[ReportScheduler] 开始生成每日信号汇总...")
    try:
        from datetime import date, timedelta

        today = date.today()
        today_str = today.isoformat()
        yesterday = today - timedelta(days=1)

        with get_db_session() as db:
            # 查询今日信号
            result = db.execute(
                text(
                    "SELECT signal_type, confidence_score, ts_code, generated_at "
                    "FROM trading_signal WHERE DATE(generated_at) = :today"
                ),
                {"today": today_str},
            )
            signals = result.fetchall() if result else []

            total_count = len(signals)
            buy_count = sum(1 for s in signals if s[0] in ("BUY", "buy"))
            sell_count = sum(1 for s in signals if s[0] in ("SELL", "sell"))
            hold_count = total_count - buy_count - sell_count
            high_conf_count = sum(1 for s in signals if s[1] and s[1] > 70)

            # ★ 信号质量回看：昨日高置信信号今日实际表现
            yesterday_signals = (
                db.execute(
                    text(
                        "SELECT signal_type, ts_code, confidence_score FROM trading_signal "
                        "WHERE DATE(generated_at) = :yesterday AND signal_type = 'BUY' AND confidence_score > 50"
                    ),
                    {"yesterday": yesterday.isoformat()},
                ).fetchall()
                if signals
                else []
            )

            hit_count = 0
            hit_detail = []
            for ys in yesterday_signals or []:
                ts_code = ys[1]
                conf = ys[2] if ys[2] else 50
                # 查今日涨跌（从 daily_quote）
                kline = db.execute(
                    text(
                        "SELECT open, close, pct_change FROM daily_quote WHERE ts_code = :code AND trade_date = :td"
                    ),
                    {"code": ts_code, "td": today.strftime("%Y%m%d")},
                ).fetchone()
                if kline:
                    pct = float(kline[2] or 0)
                    hit = pct > 0  # 看多信号涨了=命中
                    if hit:
                        hit_count += 1
                    hit_detail.append(
                        {
                            "ts_code": ts_code,
                            "conf": int(conf),
                            "pct_chg": round(pct, 2),
                            "hit": hit,
                        }
                    )

            yesterday_total = len(hit_detail)
            hit_rate = (
                round(hit_count / max(yesterday_total, 1) * 100, 1) if yesterday_total else None
            )

            # 查询今日已执行的订单数（如果有执行记录表）
            executed_count = 0
            try:
                exec_result = db.execute(
                    text("SELECT COUNT(*) FROM orders WHERE DATE(created_at) = :today"),
                    {"today": today_str},
                )
                row = exec_result.fetchone()
                executed_count = row[0] if row else 0
            except Exception as e:
                logger.debug("查询今日执行数失败（表可能不存在）: %s", e)

        # 构建汇总内容
        hit_text = (
            f"昨日信号命中率: {hit_count}/{yesterday_total} = {hit_rate}%"
            if yesterday_total
            else "昨日无高置信信号"
        )
        summary_content = (
            f"**日期**: {today_str}\n"
            f"**信号总数**: {total_count}\n"
            f"**买入信号**: {buy_count} | **卖出信号**: {sell_count} | **观望**: {hold_count}\n"
            f"**高置信度(>70%)**: {high_conf_count}\n"
            f"**已执行订单**: {executed_count}\n"
            f"**未执行**: {total_count - executed_count}\n"
            f"**{hit_text}**\n\n"
        )

        if total_count > 0:
            # 列出高置信度信号
            high_conf_signals = [s for s in signals if s[1] and s[1] > 70]
            if high_conf_signals:
                summary_content += "**高置信度信号明细:**\n"
                for s in high_conf_signals[:5]:
                    summary_content += f"- {s[2]} | {s[0]} | 置信度 {s[1]:.0f}%\n"
        else:
            summary_content += "_今日无交易信号生成_"

        # 推送飞书
        try:
            from core.config import settings

            from services.feishu_alert import AlertLevel, AlertType, get_alert_service

            alert = get_alert_service(settings.FEISHU_WEBHOOK)
            if alert and alert.enabled:
                pushed = await alert.send_alert(
                    alert_type=AlertType.SIGNAL,
                    level=AlertLevel.INFO,
                    title=f"每日信号汇总 ({today})",
                    content=summary_content,
                    data={
                        "总信号数": str(total_count),
                        "已执行": str(executed_count),
                        "高置信度": str(high_conf_count),
                    },
                )
                if pushed:
                    logger.info("[ReportScheduler] 每日信号汇总已推送飞书")
                else:
                    logger.warning("[ReportScheduler] 每日信号汇总飞书推送未成功")
        except Exception as push_e:
            logger.warning(f"[ReportScheduler] 信号汇总飞书推送失败(非致命): {push_e}")

    except Exception as e:
        logger.error(f"[ReportScheduler] 每日信号汇总失败: {e}")
