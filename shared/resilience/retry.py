"""重试工具：同步/异步指数退避重试。"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable
from typing import Any

logger = logging.getLogger("shared.resilience")


def retry(
    func: Callable,
    *args: Any,
    max_retries: int = 3,
    base_delay: float = 1.0,
    max_delay: float = 30.0,
    retryable_exceptions: tuple[type[BaseException], ...] = (
        ConnectionError,
        TimeoutError,
        OSError,
    ),
    **kwargs: Any,
) -> Any:
    """同步重试——指数退避。

    Args:
        func: 被调用的函数
        max_retries: 最大重试次数
        base_delay: 基础延迟（秒），每次重试 delay = base_delay * 2^attempt
        max_delay: 最大延迟上限（秒）
        retryable_exceptions: 可重试的异常类型
    """
    last_exception: BaseException | None = None

    for attempt in range(max_retries + 1):
        try:
            return func(*args, **kwargs)
        except retryable_exceptions as e:
            last_exception = e
            if attempt == max_retries:
                logger.error(
                    "retry_exhausted func=%s attempts=%s error=%s",
                    func.__name__,
                    attempt + 1,
                    str(e)[:200],
                )
                raise

            delay = min(base_delay * (2**attempt), max_delay)
            logger.warning(
                "retry_attempt func=%s attempt=%s max_retries=%s delay=%s error=%s",
                func.__name__,
                attempt + 1,
                max_retries,
                delay,
                str(e)[:100],
            )
            time.sleep(delay)


async def retry_async(
    func: Callable,
    *args: Any,
    max_retries: int = 3,
    base_delay: float = 1.0,
    max_delay: float = 30.0,
    retryable_exceptions: tuple[type[BaseException], ...] = (
        ConnectionError,
        TimeoutError,
        OSError,
    ),
    **kwargs: Any,
) -> Any:
    """异步重试——指数退避。

    Args:
        func: 被调用的异步函数
        max_retries: 最大重试次数
        base_delay: 基础延迟（秒）
        max_delay: 最大延迟上限（秒）
        retryable_exceptions: 可重试的异常类型
    """
    last_exception: BaseException | None = None

    for attempt in range(max_retries + 1):
        try:
            return await func(*args, **kwargs)
        except retryable_exceptions as e:
            last_exception = e
            if attempt == max_retries:
                logger.error(
                    "retry_async_exhausted func=%s attempts=%s error=%s",
                    func.__name__,
                    attempt + 1,
                    str(e)[:200],
                )
                raise

            delay = min(base_delay * (2**attempt), max_delay)
            logger.warning(
                "retry_async_attempt func=%s attempt=%s max_retries=%s delay=%s error=%s",
                func.__name__,
                attempt + 1,
                max_retries,
                delay,
                str(e)[:100],
            )
            await asyncio.sleep(delay)
