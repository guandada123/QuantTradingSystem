"""多智能体协作框架 — 4 位分析师智能体

从 agents.py 拆分而来：FundamentalAnalyst / TechnicalAnalyst /
MoneyFlowAnalyst / SentimentAnalyst。导入路径仍为 services.multi_agent.agents。
"""

import logging
import math
from datetime import datetime
from typing import Any

from ..base import BaseAgent
from ..models import AnalysiResult, StockData
from ..prompts import SYSTEM_PROMPTS

logger = logging.getLogger("services.multi_agent.agents")

_ROE_METRIC = "index_weighted_avg_roe"


def _latest_roe(fina) -> float | None:
    """Extract the latest annual ROE (%) from THS financial indicator frames.

    akshare >= 1.20.41 removed ``stock_financial_abstract_ths`` and points to
    ``stock_financial_key_indicator_ths``, which returns a long table
    (``report_date`` / ``metric_name`` / ``value``); older releases return a
    wide table with a ``净资产收益率`` column.  Both shapes are accepted here.
    Unrecognised or unparsable frames return ``None`` so the caller keeps
    "N/A" instead of inventing a number.
    """
    if fina is None or getattr(fina, "empty", True):
        return None
    columns = set(fina.columns)
    if {"report_date", "metric_name", "value"} <= columns:
        rows = fina[fina["metric_name"].astype(str) == _ROE_METRIC]
        # A null report_date would sort last and win the "latest" slot.
        rows = rows.dropna(subset=["report_date"])
        if rows.empty:
            return None
        # Stable sort keeps duplicate periods in input order, so the pick is
        # reproducible instead of depending on the sort algorithm.
        rows = rows.sort_values("report_date", kind="stable")
        if rows["report_date"].duplicated().any():
            logger.warning("ROE 指标存在重复报告期，取排序后最后一行")
        if "report_name" in columns and not str(rows.iloc[-1]["report_name"]).endswith("年报"):
            logger.warning("ROE 指标最新行非年报：%s", rows.iloc[-1]["report_name"])
        raw = rows.iloc[-1]["value"]
    elif "净资产收益率" in columns and "报告期" in columns:
        rows = fina.dropna(subset=["净资产收益率", "报告期"]).sort_values("报告期", kind="stable")
        if rows.empty:
            return None
        raw = rows.iloc[-1]["净资产收益率"]
    else:
        logger.warning("ROE 指标表结构不识别，列=%s", sorted(columns))
        return None
    text = str(raw).strip().rstrip("%")
    try:
        value = float(text)
    except (TypeError, ValueError):
        return None
    # float("nan")/float("inf") parse fine; without this guard the caller
    # would render "nan%" and defeat the abstain-when-no-data check.
    if math.isnan(value) or math.isinf(value):
        return None
    return value


def _fetch_roe(ak, raw_code: str) -> float | None:
    """Query ROE through the current akshare API, falling back to the old name.

    The pinned runtime (akshare 1.20.81) only ships the renamed interface; the
    getattr branch keeps older local environments (akshare < 1.20.41) working.
    """
    fetch = getattr(ak, "stock_financial_key_indicator_ths", None)
    if fetch is not None:
        return _latest_roe(fetch(symbol=raw_code, indicator="按年度"))
    return _latest_roe(ak.stock_financial_abstract_ths(symbol=raw_code, indicator="按年度"))


# ============================================
# 基本面分析师
# ============================================


class FundamentalAnalyst(BaseAgent):
    """基本面分析师智能体"""

    def __init__(self, model_scheduler=None, ai_client=None):
        super().__init__("基本面分析师", model_scheduler, ai_client)

    def _fetch_fundamental_data(self, ts_code: str) -> dict:
        """从 AKShare 获取 PE/PB/ROE 等真实基本面数据"""
        result = {
            "pe": "N/A",
            "pb": "N/A",
            "roe": "N/A",
            "revenue_growth": "N/A",
            "profit_growth": "N/A",
        }
        try:
            raw_code = ts_code.split(".", maxsplit=1)[0]
            import akshare as ak

            # 个股信息（PE/PB）
            try:
                info = ak.stock_individual_info_em(symbol=raw_code)
                if info is not None and not info.empty:
                    info_dict = dict(zip(info["item"], info["value"]))
                    pe = info_dict.get("市盈率-动态")
                    pb = info_dict.get("市净率")
                    if pe and pe != "-":
                        result["pe"] = str(pe)
                    if pb and pb != "-":
                        result["pb"] = str(pb)
            except Exception as e:
                logger.debug(f"{self.name}: {raw_code} PE/PB 获取失败(保留 N/A): {e}")

            # ROE 从财务指标获取
            try:
                roe = _fetch_roe(ak, raw_code)
                if roe is not None:
                    result["roe"] = f"{roe:.1f}%"
            except Exception as e:
                logger.debug(f"{self.name}: {raw_code} ROE 获取失败(保留 N/A): {e}")

            logger.info(
                f"{self.name}: {raw_code} PE={result['pe']} PB={result['pb']} ROE={result['roe']}"
            )
        except ImportError:
            logger.warning(f"{self.name}: akshare 未安装，使用缓存数据")
        except Exception as e:
            logger.debug(f"{self.name}: {ts_code} 基本面数据获取异常: {e}")

        return result

    def analyze(
        self, stock_data: "StockData", context: dict[str, Any] | None = None
    ) -> AnalysiResult:
        """
        分析基本面
        关注：PE/PB/ROE/营收增长率/利润增长率/负债率
        """
        logger.info(f"{self.name}正在分析{stock_data.ts_code}")

        # 基本面数据采集（AKShare 实时获取 → 无可用数据时标注"数据未覆盖"）
        fundamental_data = self._fetch_fundamental_data(stock_data.ts_code)

        # 若全部 N/A → 不参与投票（避免幻觉污染）
        if all(v in (None, "N/A") for k, v in fundamental_data.items() if k != "_note"):
            logger.warning(f"{self.name}: {stock_data.ts_code} 无基本面数据，放弃分析")
            return AnalysiResult(
                agent_name=self.name,
                ts_code=stock_data.ts_code,
                signal="HOLD",
                confidence=0.0,
                reason="基本面数据未覆盖，放弃投票",
                key_indicators={},
                risks=[],
                timestamp=datetime.now(),
            )

        # 系统提示词（固定→缓存命中）+ 用户消息（仅变量→不命中）
        system_prompt = SYSTEM_PROMPTS["fundamental"]
        user_message = f"""请分析以下股票：

股票代码：{stock_data.ts_code}
股票名称：{stock_data.name}
当前价格：{stock_data.current_price:.2f}
涨跌幅：{stock_data.pct_change:.2f}%

请给出明确的交易信号（BUY/SELL/HOLD）和置信度（0-100）。"""

        analysis = self._call_ai_model(
            user_message, system_prompt=system_prompt, task_type="fundamental_analysis"
        )

        return AnalysiResult(
            agent_name=self.name,
            ts_code=stock_data.ts_code,
            signal="HOLD",  # 模拟结果
            confidence=60.0,
            reason=analysis,
            key_indicators={
                "PE": 25.5,
                "PB": 3.2,
                "ROE": 0.15,
                "revenue_growth": 0.12,
                "profit_growth": 0.18,
            },
            risks=["行业竞争加剧", "原材料价格上涨"],
            timestamp=datetime.now(),
        )


# ============================================
# 技术面分析师
# ============================================


class TechnicalAnalyst(BaseAgent):
    """技术面分析师智能体"""

    def __init__(self, model_scheduler=None, ai_client=None):
        super().__init__("技术面分析师", model_scheduler, ai_client)

    def analyze(
        self, stock_data: "StockData", context: dict[str, Any] | None = None
    ) -> AnalysiResult:
        """
        分析技术面
        关注：MA/MACD/RSI/KDJ/布林带/成交量/形态
        """
        logger.info(f"{self.name}正在分析{stock_data.ts_code}")

        # 技术指标 (当前由 AI 模型自主分析)
        # 将来可预计算后注入 prompt:
        #   Tushare daily + TA-Lib → MA/MACD/RSI/KDJ/BOLL
        tech_indicators = {
            "ma5": "N/A",
            "ma20": "N/A",
            "macd": "N/A",
            "rsi": "N/A",
            "kdj_k": "N/A",
            "_note": "需 K 线数据 (Tushare daily/pro_bar) + TA-Lib",
        }

        system_prompt = SYSTEM_PROMPTS["technical"]
        user_message = f"""请分析以下股票：

股票代码：{stock_data.ts_code}
股票名称：{stock_data.name}
当前价格：{stock_data.current_price:.2f}
开盘价：{stock_data.open:.2f}
最高价：{stock_data.high:.2f}
最低价：{stock_data.low:.2f}
成交量：{stock_data.volume}
涨跌幅：{stock_data.pct_change:.2f}%

请给出明确的交易信号（BUY/SELL/HOLD）和置信度（0-100）。"""

        analysis = self._call_ai_model(
            user_message, system_prompt=system_prompt, task_type="technical_analysis"
        )

        return AnalysiResult(
            agent_name=self.name,
            ts_code=stock_data.ts_code,
            signal="BUY",  # 模拟结果
            confidence=75.0,
            reason=analysis,
            key_indicators={
                "MA5": stock_data.current_price * 0.98,
                "MA10": stock_data.current_price * 0.97,
                "MACD": 0.5,
                "RSI": 65.0,
                "KDJ_K": 70.0,
            },
            risks=["短期涨幅较大", "成交量未能持续放大"],
            timestamp=datetime.now(),
        )


# ============================================
# 资金面分析师
# ============================================


class MoneyFlowAnalyst(BaseAgent):
    """资金面分析师智能体"""

    def __init__(self, model_scheduler=None, ai_client=None):
        super().__init__("资金面分析师", model_scheduler, ai_client)

    def analyze(
        self, stock_data: "StockData", context: dict[str, Any] | None = None
    ) -> AnalysiResult:
        """
        分析资金面
        关注：北向资金/主力资金流/大单成交/融资融券
        """
        logger.info(f"{self.name}正在分析{stock_data.ts_code}")

        # 资金流向 (当前使用 turnover_ratio context)
        # 将来可接入: Tushare moneyflow_hsgt (北向)、moneyflow (主力)
        flow_data = {
            "north_bound": "N/A",
            "main_net_inflow": "N/A",
            "margin_balance": "N/A",
            "_note": "需 Tushare moneyflow 接口 + 北向资金权限",
        }

        system_prompt = SYSTEM_PROMPTS["money_flow"]
        turnover = context.get("turnover_ratio", "N/A") if context else "N/A"
        user_message = f"""请分析以下股票：

股票代码：{stock_data.ts_code}
股票名称：{stock_data.name}
当前价格：{stock_data.current_price:.2f}
涨跌幅：{stock_data.pct_change:.2f}%
换手率：{turnover}%

请给出明确的交易信号（BUY/SELL/HOLD）和置信度（0-100）。"""

        analysis = self._call_ai_model(
            user_message, system_prompt=system_prompt, task_type="money_flow_analysis"
        )

        return AnalysiResult(
            agent_name=self.name,
            ts_code=stock_data.ts_code,
            signal="BUY",  # 模拟结果
            confidence=70.0,
            reason=analysis,
            key_indicators={
                "northbound_flow": 100000000,  # 北向资金净流入1亿
                "main_force_flow": 50000000,  # 主力资金净流入5000万
                "margin_balance": 2000000000,  # 融资余额20亿
            },
            risks=["北向资金近期流出", "解禁压力较大"],
            timestamp=datetime.now(),
        )


# ============================================
# 情绪分析师
# ============================================


class SentimentAnalyst(BaseAgent):
    """情绪分析师智能体"""

    def __init__(self, model_scheduler=None, ai_client=None):
        super().__init__("情绪分析师", model_scheduler, ai_client)

    def analyze(
        self, stock_data: "StockData", context: dict[str, Any] | None = None
    ) -> AnalysiResult:
        """
        分析市场情绪
        关注：新闻舆情/社交媒体/公告/研报/市场热度
        """
        logger.info(f"{self.name}正在分析{stock_data.ts_code}")

        # 市场情绪 (当前由 AI 模型自主分析)
        # 将来可接入: AKShare news, 东方财富公告, 通达信研报
        sentiment_data = {
            "news_score": "N/A",
            "social_heat": "N/A",
            "report_rating": "N/A",
            "_note": "需接入新闻/公告/研报数据源 + NLP 情感分析",
        }

        system_prompt = SYSTEM_PROMPTS["sentiment"]
        user_message = f"""请分析以下股票：

股票代码：{stock_data.ts_code}
股票名称：{stock_data.name}
当前价格：{stock_data.current_price:.2f}
涨跌幅：{stock_data.pct_change:.2f}%

请给出明确的交易信号（BUY/SELL/HOLD）和置信度（0-100）。"""

        analysis = self._call_ai_model(
            user_message, system_prompt=system_prompt, task_type="sentiment_analysis"
        )

        return AnalysiResult(
            agent_name=self.name,
            ts_code=stock_data.ts_code,
            signal="HOLD",  # 模拟结果
            confidence=55.0,
            reason=analysis,
            key_indicators={
                "news_sentiment": 0.6,  # 新闻情绪指数（0-1）
                "social_media_buzz": 0.7,  # 社交媒体热度
                "report_rating": "买入",  # 研报评级
                "market_fear_greed": 0.65,  # 市场恐慌/贪婪指数
            },
            risks=["负面情绪蔓延", "板块整体调整"],
            timestamp=datetime.now(),
        )
