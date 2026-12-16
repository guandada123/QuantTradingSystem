"""
共享 Trace ID 中间件 + 响应脱敏中间件（门面）

跨服务请求链路追踪 + 统一响应体敏感信息脱敏。
- 从 X-Request-ID / X-Trace-ID 请求头提取或生成 UUID
- 注入到日志记录 (request_id 字段)
- 添加到响应头
- 存储到 request.state.trace_id 供下游使用
- 自动脱敏日志中的敏感请求头（Authorization, API Key 等）
- 自动脱敏 JSON 响应体中的敏感字段（API Key, Token, Secret, Password 等）

实现拆分至：
- context.py：trace_id_var
- headers.py：SENSITIVE_HEADERS / sanitize_header_value / sanitize_headers
- logging_support.py：_original_factory / _record_factory / _inject_request_id /
  TraceIDFilter / TraceIDMiddleware / get_trace_headers / setup_trace_logging
- structured.py：setup_structured_logging
- sanitizer.py：SENSITIVE_FIELD_NAMES / sanitize_response_value / ResponseSanitizerMiddleware

外部导入路径 ``shared.middleware.{TraceIDMiddleware, ResponseSanitizerMiddleware,
trace_id_var, get_trace_headers, setup_trace_logging, sanitize_*, ...}`` 保持不变。
"""

from .context import trace_id_var
from .headers import (
    _SENSITIVE_VALUE_RE,
    SENSITIVE_HEADERS,
    sanitize_header_value,
    sanitize_headers,
)
from .logging_support import (
    TraceIDFilter,
    TraceIDMiddleware,
    _inject_request_id,
    _original_factory,
    _record_factory,
    get_trace_headers,
    setup_trace_logging,
)
from .sanitizer import (
    _REDACTED,
    _SENSITIVE_VALUE_PATTERN,
    SENSITIVE_FIELD_NAMES,
    ResponseSanitizerMiddleware,
    sanitize_response_value,
)
from .structured import setup_structured_logging

__all__ = [
    "SENSITIVE_FIELD_NAMES",
    "SENSITIVE_HEADERS",
    "ResponseSanitizerMiddleware",
    "TraceIDFilter",
    "TraceIDMiddleware",
    "_REDACTED",
    "_SENSITIVE_VALUE_PATTERN",
    "_SENSITIVE_VALUE_RE",
    "_inject_request_id",
    "_original_factory",
    "_record_factory",
    "get_trace_headers",
    "sanitize_header_value",
    "sanitize_headers",
    "sanitize_response_value",
    "setup_structured_logging",
    "setup_trace_logging",
    "trace_id_var",
]
