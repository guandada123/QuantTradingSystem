"""请求头敏感值脱敏（Authorization / API Key / Cookie 等）。"""

import re

# 敏感请求头列表 — 日志中需自动脱敏
SENSITIVE_HEADERS: frozenset[str] = frozenset(
    {
        "authorization",
        "x-api-key",
        "cookie",
        "set-cookie",
        "x-auth-token",
        "proxy-authorization",
    }
)

# Header 值脱敏正则：Bearer token, Basic auth, API key 等
_SENSITIVE_VALUE_RE = re.compile(r"(?i)(Bearer\s+|Basic\s+|Token\s+|key\s+)([\w\-._~+/]+=*)")


def sanitize_header_value(key: str, value: str) -> str:
    """对单个请求头值进行脱敏处理。

    敏感头（如 Authorization / X-API-Key / Cookie）的值一律脱敏：
    - 能识别出认证方案前缀（Bearer / Basic / Token / key）时保留前缀，
      仅遮蔽凭据本体，便于排障（如 "Bearer ***"）。
    - 无法识别前缀时（如裸 API Key "sk-xxx"、Cookie "session=abc"），
      整体替换为 "***" —— 绝不能原样落日志。
    非敏感头原样返回。
    """
    if key.lower() not in SENSITIVE_HEADERS:
        return value
    if not value:
        return value
    redacted = _SENSITIVE_VALUE_RE.sub(r"\1***", value)
    # 未命中已知方案前缀 → 整体遮蔽（防止裸密钥泄漏）
    return redacted if redacted != value else "***"


def sanitize_headers(headers: dict[str, str]) -> dict[str, str]:
    """对请求头字典进行脱敏，返回新字典（不修改原始数据）。"""
    return {k: sanitize_header_value(k, v) for k, v in headers.items()}
