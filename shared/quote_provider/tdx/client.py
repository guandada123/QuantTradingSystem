"""TdxQuoteProvider 客户端 mixin：tdx-connector HTTP API / 子进程 MCP 调用。"""

import json
import logging
import subprocess
from typing import Any

from .contracts import _TdxQuoteProviderContract

logger = logging.getLogger("shared.quote_provider.tdx")


class _ClientMixin(_TdxQuoteProviderContract):
    """tdx-connector HTTP API / 子进程 MCP 调用"""

    def _call_mcp(self, action: str, params: dict) -> Any:
        """
        调用 tdx-connector MCP。
        优先尝试 HTTP API，失败后降级到子进程调用。
        """
        # 策略 1：HTTP API（Docker 环境）
        if self._api_url:
            try:
                import httpx

                resp = httpx.post(
                    f"{self._api_url.rstrip('/')}/mcp/{action}",
                    json=params,
                    timeout=10.0,
                )
                if resp.status_code == 200:
                    return resp.json().get("data", resp.json())
                logger.warning(f"tdx HTTP API 返回 {resp.status_code}: {resp.text}")
            except Exception as e:
                logger.warning(f"tdx HTTP API 调用失败: {e}")

        # 策略 2：子进程 MCP（本地开发环境）
        if self._mcp_cmd:
            try:
                cmd = self._mcp_cmd.split()
                input_data = json.dumps({"action": action, "params": params})
                proc = subprocess.run(
                    cmd,
                    input=input_data,
                    capture_output=True,
                    text=True,
                    timeout=15,
                )
                if proc.returncode == 0 and proc.stdout:
                    return json.loads(proc.stdout)
                logger.warning(f"tdx MCP 子进程返回空: {proc.stderr[:200]}")
            except Exception as e:
                logger.warning(f"tdx MCP 子进程失败: {e}")

        return None
