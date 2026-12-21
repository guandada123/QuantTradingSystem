"""
回测报告生成服务 v1.0（门面）
支持日报/周报/月报自动生成，输出飞书卡片 + Markdown格式

实现拆分至：
- constants.py：DEFAULT_STRATEGIES 默认策略列表
- banned.py：_exclude_banned（ST/科创板过滤）
- contracts.py：跨 mixin 成员声明（仅供类型检查）
- data.py：_fetch_backtest_data / _default_start_date / _probe_data_freshness
- ranking.py：Walk-Forward 判据与候选排序（_wf_* / _rank_trades_first / _select_wf_candidates）
- formatting.py：_format_markdown / _format_feishu_card
- generation.py：generate_daily_report / generate_weekly_report / generate_monthly_report /
  generate_daily_review
- brief.py：generate_daily_brief

外部导入路径 ``services.report_service.{ReportService, report_service, DEFAULT_STRATEGIES,
_exclude_banned, TRADABLE_BOARDS, classify_board}`` 保持不变。
"""

import logging
from datetime import date, timedelta

from sqlalchemy import text

from ..report_instruments import TRADABLE_BOARDS, classify_board, normalize_ts_code
from .banned import _exclude_banned
from .brief import _BriefMixin
from .constants import DEFAULT_STRATEGIES
from .data import _DataMixin
from .formatting import _FormattingMixin
from .generation import _GenerationMixin
from .ranking import _RankingMixin

logger = logging.getLogger(__name__)

__all__ = [
    "DEFAULT_STRATEGIES",
    "ReportService",
    "TRADABLE_BOARDS",
    "classify_board",
    "normalize_ts_code",
    "report_service",
]


class ReportService(
    _DataMixin,
    _RankingMixin,
    _FormattingMixin,
    _GenerationMixin,
    _BriefMixin,
):
    """回测报告生成服务"""

    def __init__(self, stock_pool: list[str] | None = None):
        """
        Args:
            stock_pool: 默认回测股票池。不传则从数据库 daily_kline 表读取有K线数据的股票。
        """
        if stock_pool:
            self.stock_pool = [normalize_ts_code(c) for c in stock_pool]
        else:
            self.stock_pool = self._load_stock_pool_from_db()

    def _get_stock_name(self, ts_code: str) -> str:
        """查询单只股票名称（委托 shared.stock_name）"""
        from shared.stock_name import resolve_name

        name: str = resolve_name(ts_code)
        return name

    def _load_stock_pool_from_db(self) -> list[str]:
        """从数据库读取有足够K线数据且流动性好的股票作为回测池

        v2.2 优化: 从 3494 只全量 → 过滤成交量/换手率 → ~500 只（节省 85% 算力）
        规则: 近20日均成交额>=3亿 OR 换手率>=1% → 排除僵尸股/仙股
        ⚠️ 2026-07-29 加: 排除 ST/*ST 股(样本污染) + 科创板(68%/689, Claw禁买)
        """
        min_date = date.today() - timedelta(days=60)

        try:
            from models.database import get_db_session

            with get_db_session() as db:
                # 查询用于流动性筛选的基准交易日
                # 2026-09-03 修复: 直接用 MAX(trade_date) 会踩到"当日只导入了部分股票"的坑
                # —— 09-02 仅 44 行(前一日 4893 行)且 amount 未灌完, 导致 amount>=3亿 命中 0 只,
                #    静默降级到全量池(4579 只, 是正常池 ~1242 只的 3.7 倍)。
                # 改为取"最后一个数据完整的交易日"(当日记录数 >= 1000), 缺失时再退回 MAX。
                latest_date_row = db.execute(
                    text("""SELECT trade_date FROM daily_quote
                            GROUP BY trade_date
                            HAVING COUNT(*) >= 1000
                            ORDER BY trade_date DESC LIMIT 1""")
                ).fetchone()
                if not latest_date_row:
                    latest_date_row = db.execute(
                        text("SELECT MAX(trade_date) FROM daily_quote")
                    ).fetchone()
                latest_date = latest_date_row[0] if latest_date_row else None
                if latest_date:
                    logger.info(
                        f"[ReportService] 流动性筛选基准日 = {latest_date} (跳过未灌完的交易日)"
                    )

                if latest_date:
                    # 过滤流动性：当日总成交额 >= 3亿
                    # 单位：daily_quote.amount 为「千元」（与 Tushare daily 一致，2026-12-21 起全表统一），
                    # 3 亿元 = 300,000 千元。此前按「元」写成 300000000，只有腾讯回补（股/元）写入的行能命中。
                    result = db.execute(
                        text("""SELECT ts_code FROM daily_quote
                           WHERE trade_date = :ld
                           AND volume > 0
                           AND amount >= 300000
                           AND (ts_code LIKE '60%' OR ts_code LIKE '00%' OR ts_code LIKE '30%' OR ts_code LIKE '68%')
                           ORDER BY ts_code"""),
                        {"ld": latest_date},
                    )
                    codes = (
                        [normalize_ts_code(row[0]) for row in result.fetchall()] if result else []
                    )
                    if codes:
                        codes, st_ok = _exclude_banned(codes)
                        logger.info(
                            f"[ReportService] 从 daily_quote 加载 {len(codes)} 只流动性充足股票"
                            f"(已排科创{'/ST' if st_ok else '，⚠️ST未过滤'}): "
                            f"{codes[:5]}..."
                        )
                        return codes

                # 降级：无最新日数据时回退到原始查询
                result = db.execute(
                    text("""SELECT ts_code FROM daily_quote
                       WHERE trade_date >= :min_date
                       AND (ts_code LIKE '60%' OR ts_code LIKE '00%' OR ts_code LIKE '30%' OR ts_code LIKE '68%')
                       GROUP BY ts_code
                       HAVING COUNT(*) >= 20
                       ORDER BY ts_code"""),
                    {"min_date": min_date},
                )
                codes = [normalize_ts_code(row[0]) for row in result.fetchall()] if result else []
                if codes:
                    codes, st_ok = _exclude_banned(codes)
                    logger.info(
                        f"[ReportService] 从 daily_quote 加载 {len(codes)} 只回测股票"
                        f"（降级模式,已排科创{'/ST' if st_ok else '，⚠️ST未过滤'}）: "
                        f"{codes[:5]}..."
                    )
                    return codes
        except Exception as e:
            logger.warning(f"[ReportService] 从 daily_quote 加载失败: {e}")
        # 2) 回退 daily_kline (小样本池)
        try:
            from models.database import get_db_session

            with get_db_session() as db:
                result = db.execute(
                    text("""SELECT ts_code FROM daily_kline
                       WHERE trade_date >= :min_date
                       GROUP BY ts_code
                       HAVING COUNT(*) >= 20
                       ORDER BY ts_code"""),
                    {"min_date": min_date.isoformat()},
                )
                codes = [row[0] for row in result.fetchall()] if result else []
                if codes:
                    codes = [normalize_ts_code(c) for c in codes]
                    codes, st_ok = _exclude_banned(codes)
                    logger.info(
                        f"[ReportService] 从 daily_kline 加载 {len(codes)} 只回测股票"
                        f"(已排科创{'/ST' if st_ok else '，⚠️ST未过滤'}): {codes[:5]}..."
                    )
                    return codes
        except Exception as e:
            logger.warning(f"[ReportService] 从 daily_kline 加载失败: {e}")
        # 兜底
        logger.warning("[ReportService] 使用兜底股票池: 000001.SZ")
        return ["000001.SZ"]


# 全局单例
report_service = ReportService()
