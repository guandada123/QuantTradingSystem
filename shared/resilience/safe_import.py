"""安全导入工具：导入失败返回 None 而非使服务崩溃。"""

import logging
from typing import Any

logger = logging.getLogger("shared.resilience")


def safe_import(module_name: str, package: str | None = None) -> Any | None:
    """安全导入——导入失败返回 None 而不是崩溃。

    Usage:
        ak = safe_import("akshare")
        if ak is None:
            logger.warning("akshare not available, using fallback")
    """
    try:
        return __import__(module_name, fromlist=[package] if package else None)
    except ImportError as e:
        logger.warning("safe_import_failed module=%s error=%s", module_name, str(e))
        return None
    except Exception as e:
        logger.error("safe_import_crashed module=%s error=%s", module_name, str(e))
        return None
