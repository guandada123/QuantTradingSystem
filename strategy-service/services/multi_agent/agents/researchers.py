"""多智能体协作框架 — 多空研究员智能体

从 agents.py 拆分而来：BullResearcher / BearResearcher。
导入路径仍为 services.multi_agent.agents。
"""

import logging
from datetime import datetime

from ..base import BaseAgent
from ..models import AnalysiResult, DebateArgument
from ..prompts import SYSTEM_PROMPTS

logger = logging.getLogger("services.multi_agent.agents")


# ============================================
# 研究员智能体（多空辩论）
# ============================================


class BullResearcher(BaseAgent):
    """看涨研究员智能体"""

    def __init__(self, model_scheduler=None, ai_client=None):
        super().__init__("看涨研究员", model_scheduler, ai_client)

    def debate(self, analysis_results: list[AnalysiResult]) -> DebateArgument:
        """
        从多头视角解读分析结果
        """
        logger.info(f"{self.name}正在进行多空辩论（多头观点）")

        # 汇总所有分析结果
        analysis_summary = "\n".join(
            [
                f"- {r.agent_name}: 信号={r.signal}, 置信度={r.confidence:.1f}, 理由={r.reason[:100]}..."
                for r in analysis_results
            ]
        )

        system_prompt = SYSTEM_PROMPTS["bull_debate"]
        user_message = f"""请基于以下分析结果，从多头视角进行辩论：

{analysis_summary}"""

        debate_result = self._call_ai_model(
            user_message, system_prompt=system_prompt, task_type="debate"
        )

        return DebateArgument(
            agent_name=self.name,
            stance="BULL",
            argument=debate_result,
            evidence=[
                "技术指标显示金叉",
                "主力资金持续流入",
                "北向资金大幅加仓",
                "利好公告即将发布",
            ],
            confidence=72.0,
            timestamp=datetime.now(),
        )


class BearResearcher(BaseAgent):
    """看跌研究员智能体"""

    def __init__(self, model_scheduler=None, ai_client=None):
        super().__init__("看跌研究员", model_scheduler, ai_client)

    def debate(self, analysis_results: list[AnalysiResult]) -> DebateArgument:
        """
        从空头视角解读分析结果
        """
        logger.info(f"{self.name}正在进行多空辩论（空头观点）")

        # 汇总所有分析结果
        analysis_summary = "\n".join(
            [
                f"- {r.agent_name}: 信号={r.signal}, 置信度={r.confidence:.1f}, 理由={r.reason[:100]}..."
                for r in analysis_results
            ]
        )

        system_prompt = SYSTEM_PROMPTS["bear_debate"]
        user_message = f"""请基于以下分析结果，从空头视角进行辩论：

{analysis_summary}"""

        debate_result = self._call_ai_model(
            user_message, system_prompt=system_prompt, task_type="debate"
        )

        return DebateArgument(
            agent_name=self.name,
            stance="BEAR",
            argument=debate_result,
            evidence=[
                "估值过高，PE超过行业平均",
                "主力资金开始流出",
                "技术指标显示超买",
                "即将面临解禁压力",
            ],
            confidence=68.0,
            timestamp=datetime.now(),
        )
