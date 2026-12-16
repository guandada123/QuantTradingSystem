"""JSON 响应体敏感字段脱敏中间件（SEC-04）。"""

import json
import re

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

# ============================================================
#  Response Body 脱敏中间件 — SEC-04
# ============================================================

# 默认敏感字段名称集合（递归匹配 JSON key）
SENSITIVE_FIELD_NAMES: frozenset[str] = frozenset(
    {
        "api_key",
        "apikey",
        "secret",
        "secret_key",
        "secretkey",
        "token",
        "access_token",
        "refresh_token",
        "password",
        "passwd",
        "pwd",
        "jwt",
        "private_key",
        "privatekey",
        "client_secret",
        "clientsecret",
        "auth_token",
        "authtoken",
        "session_key",
        "sessionkey",
    }
)

# 敏感值正则（匹配常见的密钥/令牌格式）
_SENSITIVE_VALUE_PATTERN = re.compile(
    r"(?i)(sk-[\w\-]+|eyJ[\w\-]+|AKIA[\w\-]+|Bearer\s+[\w\-._~+/]+=*)"
)

# 脱敏替换值
_REDACTED = "***REDACTED***"


def sanitize_response_value(key: str, value: object) -> object:
    """递归脱敏响应体中的敏感字段值。

    支持嵌套 dict / list 结构。
    支持标量值（如 api_key 位于值内）和结构键名匹配。
    """
    if isinstance(value, dict):
        return {k: sanitize_response_value(k, v) for k, v in value.items()}
    if isinstance(value, list):
        return [sanitize_response_value(key, item) for item in value]

    if isinstance(value, str):
        # 键名匹配：key 本身是敏感字段名
        if key.lower() in SENSITIVE_FIELD_NAMES:
            return _REDACTED
        # 值匹配：字符串值包含敏感模式
        if _SENSITIVE_VALUE_PATTERN.search(value):
            return _REDACTED

    return value


class ResponseSanitizerMiddleware(BaseHTTPMiddleware):
    """ASGI 中间件：拦截 JSON 响应体，脱敏敏感字段。

    仅在 Content-Type 为 application/json 时生效。
    非 JSON 响应（HTML 静态文件、流式响应等）直接通过。
    """

    def __init__(
        self,
        app,
        extra_sensitive_fields: set[str] | None = None,
    ):
        super().__init__(app)
        if extra_sensitive_fields:
            global SENSITIVE_FIELD_NAMES  # noqa: PLW0603
            SENSITIVE_FIELD_NAMES = SENSITIVE_FIELD_NAMES | frozenset(
                f.lower() for f in extra_sensitive_fields
            )

    async def dispatch(self, request: Request, call_next):
        response = await call_next(request)

        # 仅处理 JSON 响应
        content_type = response.headers.get("content-type", "")
        if not content_type.startswith("application/json"):
            return response

        # 已经是 StreamResponse 或空响应时跳过
        if not hasattr(response, "body_iterator"):
            return response

        try:
            # 读取原始 body
            body_parts: list[bytes] = []
            async for chunk in response.body_iterator:
                body_parts.append(chunk)
            body_bytes = b"".join(body_parts)

            if not body_bytes:
                return Response(
                    content=b"",
                    status_code=response.status_code,
                    headers=dict(response.headers),
                    media_type="application/json",
                )

            # 解析 JSON → 脱敏 → 重新序列化
            body_obj = json.loads(body_bytes)
            sanitized = sanitize_response_value("", body_obj)
            sanitized_bytes = json.dumps(sanitized, ensure_ascii=False).encode("utf-8")

            # 构建新响应（保留原始 headers，但不保留 Content-Length — 新 body 长度可能变化）
            new_headers = {
                k: v
                for k, v in response.headers.items()
                if k.lower() not in ("content-length", "content-encoding")
            }
            new_headers["content-length"] = str(len(sanitized_bytes))

            return Response(
                content=sanitized_bytes,
                status_code=response.status_code,
                headers=new_headers,
                media_type="application/json",
            )
        except (json.JSONDecodeError, TypeError, AttributeError):
            # 非标准 JSON 体或解析错误时直接放行
            return response
