"""
LLM客户端 — 封装 DeepSeek / OpenCode Go API 调用
提供选股分析、每日复盘等 AI 能力

OpenCode Go 接入说明（2026-12-22）：
  Go 订阅端点与 OpenAI Chat Completions 兼容，但要求客户端标识自身
  User-Agent，并在每个对话携带稳定的 x-opencode-session 请求头。
  当 DEEPSEEK_BASE_URL 指向 opencode.ai 时自动启用这两个头；
  其他端点行为保持不变，既有测试契约不受影响。
"""

import hashlib
import json
import logging
from typing import Any

import httpx
from core.config import settings

logger = logging.getLogger(__name__)


class LLMClient:
    """DeepSeek AI 模型调用客户端

    通过 httpx.AsyncClient 直接调用 DeepSeek chat/completions API
    （不使用 openai 库，避免额外依赖）
    """

    def __init__(
        self,
        api_key: str | None = None,
        base_url: str | None = None,
        model: str | None = None,
        timeout: int | None = None,
    ):
        self.api_key = api_key or settings.DEEPSEEK_API_KEY
        self.base_url = (base_url or settings.DEEPSEEK_BASE_URL).rstrip("/")
        self.model = model or settings.DEEPSEEK_MODEL
        # timeout=0 是合法值（httpx: 立即超时）；只有未传（None）才回落 settings
        self.timeout = settings.AI_TIMEOUT_SECONDS if timeout is None else timeout
        self._is_opencode_go = "opencode.ai" in self.base_url

    def _build_headers(self, messages: list[dict]) -> dict[str, str]:
        """Build request headers; OpenCode Go requires agent UA and session id."""
        headers: dict[str, str] = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        if self._is_opencode_go:
            seed = ""
            for msg in messages:
                if isinstance(msg, dict) and msg.get("role") == "user":
                    content = msg.get("content")
                    seed = (
                        content
                        if isinstance(content, str)
                        else json.dumps(content, ensure_ascii=False, sort_keys=True)
                    )
                    break
            if not seed:
                seed = json.dumps(messages, ensure_ascii=False, sort_keys=True)
            headers["User-Agent"] = "qts-ai-scheduler/1.0"
            headers["x-opencode-session"] = (
                "qts-" + hashlib.sha256(seed.encode("utf-8")).hexdigest()[:24]
            )
        return headers

    async def chat(
        self,
        messages: list[dict],
        temperature: float = 0.7,
        max_tokens: int = 2000,
    ) -> dict[str, Any]:
        """调用 DeepSeek chat/completions API

        Args:
            messages: 对话消息列表 [{"role": "user", "content": "..."}]
            temperature: 生成温度 (0-1)
            max_tokens: 最大输出 token 数

        Returns:
            DeepSeek API 完整响应

        Raises:
            ValueError: API Key 未配置
            httpx.HTTPError: API 调用失败
        """
        if not self.api_key:
            if self._is_opencode_go:
                # 容器内实际读的是 DEEPSEEK_API_KEY（compose 从根 .env 的 OPENCODE_GO_API_KEY 映射）
                raise ValueError(
                    "OPENCODE_GO_API_KEY 未配置（容器内变量名为 DEEPSEEK_API_KEY），请在 .env 中设置"
                )
            raise ValueError("DEEPSEEK_API_KEY 未配置，请在 .env 中设置")

        async with httpx.AsyncClient(timeout=self.timeout) as client:
            body: dict[str, Any] = {
                "model": self.model,
                "messages": messages,
                "temperature": temperature,
                "max_tokens": max_tokens,
            }
            if self._is_opencode_go:
                # OpenCode Go 订阅端点支持 OpenAI 风格 reasoning_effort；
                # deepseek-v4.1-flash / glm-5.3-flash 支持 low/high/max，取 max。
                body["reasoning_effort"] = "max"

            response = await client.post(
                f"{self.base_url}/chat/completions",
                headers=self._build_headers(messages),
                json=body,
            )
            response.raise_for_status()
            resp_data: dict[str, Any] = response.json()
            return resp_data

    async def analyze_stock(self, stock_data: dict) -> str:
        """AI 分析单只股票

        从技术面和基本面两个维度给出简要分析。
        返回纯文本分析结果（300字以内）。
        """
        prompt = (
            "请对以下A股股票进行技术面和基本面分析：\n\n"
            f"股票代码: {stock_data.get('ts_code', 'N/A')}\n"
            f"股票名称: {stock_data.get('name', 'N/A')}\n"
            f"最新价格: {stock_data.get('price', 'N/A')}\n"
            f"涨跌幅: {stock_data.get('pct_chg', 'N/A')}%\n"
            f"成交量: {stock_data.get('vol', 'N/A')}\n"
            f"市盈率: {stock_data.get('pe', 'N/A')}\n"
            f"市净率: {stock_data.get('pb', 'N/A')}\n\n"
            "请从以下维度分析（300字以内，用中文）：\n"
            "1. 技术面趋势判断\n"
            "2. 基本面概况\n"
            "3. 短期风险提示\n"
            "4. 操作建议"
        )

        # 2026-12-23 审计修复：Go 端 reasoning_effort=max 吃掉 max_tokens，
        # 实测 500 时 reasoning=504 / output=500 / content 为空；抬到 2000 留余量。
        result = await self.chat(
            messages=[{"role": "user", "content": prompt}],
            temperature=0.5,
            max_tokens=2000,
        )
        try:
            content: str = (result.get("choices") or [{}])[0].get("message", {}).get("content", "")
            return content
        except (IndexError, AttributeError, KeyError):
            return ""

    async def generate_review(self, market_data: dict) -> str:
        """生成每日复盘报告

        基于市场数据（指数、板块、资金流向等）生成结构化复盘。
        返回纯文本复盘报告（500字以内）。
        """
        prompt = (
            "请根据以下A股市场数据生成今日复盘报告：\n\n"
            "大盘指数:\n"
            f"{json.dumps(market_data.get('indices', []), ensure_ascii=False, indent=2)}\n\n"
            "行业板块:\n"
            f"{json.dumps(market_data.get('sectors', []), ensure_ascii=False, indent=2)}\n\n"
            f"涨跌家数: 上涨 {market_data.get('advance', 0)} 家，"
            f"下跌 {market_data.get('decline', 0)} 家\n"
            f"北向资金: {market_data.get('north_flow', 'N/A')} 亿元\n"
            f"成交额: {market_data.get('volume', 'N/A')} 亿元\n\n"
            "请生成包含以下内容的复盘报告（500字以内，用中文）：\n"
            "1. 大盘走势回顾\n"
            "2. 热点板块分析\n"
            "3. 资金面概况\n"
            "4. 明日展望"
        )

        # 2026-12-23 审计修复：同 analyze_stock，思考模式下 1000 预算偏紧，抬到 3000。
        result = await self.chat(
            messages=[{"role": "user", "content": prompt}],
            temperature=0.7,
            max_tokens=3000,
        )
        try:
            content: str = (result.get("choices") or [{}])[0].get("message", {}).get("content", "")
            return content
        except (IndexError, AttributeError, KeyError):
            return ""
