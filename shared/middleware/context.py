"""请求链路追踪 ContextVar。"""

import contextvars

# ContextVar 用于在异步上下文中传递 trace_id（兼容 asyncio）
trace_id_var: contextvars.ContextVar[str] = contextvars.ContextVar("trace_id", default="")
