"""Wind CLI 调用与基础转换工具（WIND_CLI / _call_cli / 代码转换）。"""

import json
import logging
import os
import subprocess
from pathlib import Path

logger = logging.getLogger("shared.quote_provider.wind")

WIND_CLI = Path(
    os.environ.get(
        "WIND_CLI_PATH",
        str(Path.home() / ".agents" / "skills" / "wind-mcp-skill" / "scripts" / "cli.mjs"),
    )
)

DEFAULT_INDEX_CODES = [
    "000001.SH",
    "399001.SZ",
    "399006.SZ",
    "000688.SH",
    "899050.BJ",
    "000300.SH",
    "000905.SH",
    "000852.SH",
]


def _wind_available() -> bool:
    """Wind CLI 可用且未被环境变量禁用。"""
    if os.environ.get("WIND_AVAILABLE", "1") == "0":
        return False
    return WIND_CLI.exists()


def _call_cli(server_type: str, tool_name: str, params: dict, timeout: int = 15) -> dict | None:
    """调用 Wind CLI，返回 {columns, rows} 或 None。"""
    if not _wind_available():
        return None
    try:
        params_json = json.dumps(params, ensure_ascii=False)
        r = subprocess.run(
            ["node", str(WIND_CLI), "call", server_type, tool_name, params_json],
            capture_output=True,
            text=True,
            timeout=timeout,
            cwd=str(WIND_CLI.parent.parent),
        )
        if r.returncode != 0:
            return None
        payload = json.loads(r.stdout)
        text_payload = payload.get("content", [{}])[0].get("text", "")
        if not text_payload:
            return None
        data = json.loads(text_payload)
        raw = data.get("data", {})
        if not raw:
            return None

        # analytics_data 嵌套格式
        if isinstance(raw, dict) and "data" in raw and isinstance(raw["data"], list):
            raw = raw["data"][0] if raw["data"] else {}

        return {
            "columns": [c["name"] for c in raw.get("columns", [])],
            "rows": raw.get("rows", []),
        }
    except (json.JSONDecodeError, subprocess.TimeoutExpired, FileNotFoundError, Exception) as e:
        logger.debug("Wind CLI 调用失败 %s.%s: %s", server_type, tool_name, e)
        return None


def _to_float(v) -> float | None:
    try:
        return float(v)
    except (ValueError, TypeError):
        return None


def _to_int(v) -> int | None:
    try:
        return int(float(v))
    except (ValueError, TypeError):
        return None


def _ts_code_to_wind(ts_code: str) -> str:
    """将 ts_code 转为 Wind 标准码（QTS 用 .SH/.SZ 格式，Wind 也用同样格式）"""
    code = ts_code.strip()
    if "." not in code:
        if code.startswith(("6", "9")):
            return f"{code}.SH"
        elif code.startswith(("0", "3")):
            return f"{code}.SZ"
        elif code.startswith(("8", "4")):
            return f"{code}.BJ"
        return code
    return code


def _plain_code(ts_code: str) -> str:
    """去后缀: 600519.SH → 600519"""
    return ts_code.partition(".")[0]
