"""
execution-service 测试公共 fixtures 和工具函数。
"""

import os
import sys
import tempfile
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

# ---- Python Path Setup ----
_TEST_DIR = os.path.dirname(__file__)
_SERVICE_DIR = os.path.join(_TEST_DIR, "..")
sys.path.insert(0, _SERVICE_DIR)

# ---- Environment Cleanup ----
os.environ.pop("MINIQMT_USER", None)
os.environ.pop("MINIQMT_PASSWORD", None)
os.environ.pop("REDIS_URL", None)
os.environ.pop("ALLOW_OFF_HOURS_TRADING", None)
os.environ["ENV"] = "test"
# 显式空值覆盖本机配置。只 pop 会令 Settings 从 .env 回填。
os.environ["FEISHU_WEBHOOK"] = ""
os.environ["QTS_FEISHU_WEBHOOK_URL"] = ""


def _deny_test_network(event, args):
    # 覆盖导入期、异步任务和后台线程；TestClient 的进程内请求不走网络。
    if event in {"socket.connect", "socket.sendto", "socket.getaddrinfo"}:
        raise RuntimeError("execution unit tests require an in-process transport")


sys.addaudithook(_deny_test_network)
# 使用独立临时 SQLite 文件（覆盖 .env 中的 postgres URL），避免接触工作树/运行库。
_TEST_DB_TEMP = tempfile.TemporaryDirectory(prefix="qts-execution-tests-")
_TEST_DB_DIR = _TEST_DB_TEMP.name
os.environ["DATABASE_URL"] = f"sqlite:///{os.path.join(_TEST_DB_DIR, 'test_quant_execution.db')}"

# ---- Rate Limiter Bypass for Tests ----
# 替换 dispatch 为透传，避免测试中触发 429 Too Many Requests
from shared.rate_limiter import RateLimitMiddleware


async def _rate_limit_passthrough(self, request, call_next):
    return await call_next(request)


RateLimitMiddleware.dispatch = _rate_limit_passthrough


# ============================================================
#  Application Fixtures
# ============================================================


@pytest.fixture(scope="session")
def app():
    """Create the FastAPI application for testing (session-scoped)."""
    from main import app as _app

    return _app


@pytest.fixture
def client(app):
    """FastAPI TestClient — per-test isolation."""
    from fastapi.testclient import TestClient

    return TestClient(app)


# ============================================================
#  Mock Order Fixtures
# ============================================================


@pytest.fixture
def mock_order() -> dict[str, Any]:
    """Mock buy order data."""
    return {
        "order_id": "ord_test_001",
        "ts_code": "000001.SZ",
        "direction": "BUY",
        "quantity": 100,
        "price": 12.50,
        "status": "PENDING",
        "created_at": "2026-06-11T10:00:00",
    }


@pytest.fixture
def mock_order_book() -> list[dict[str, Any]]:
    """Mock order book (bid/ask depth)."""
    return {
        "ts_code": "000001.SZ",
        "bids": [
            {"price": 12.49, "volume": 5000},
            {"price": 12.48, "volume": 10000},
            {"price": 12.47, "volume": 8000},
        ],
        "asks": [
            {"price": 12.51, "volume": 3000},
            {"price": 12.52, "volume": 12000},
            {"price": 12.53, "volume": 6000},
        ],
    }


@pytest.fixture
def mock_position() -> dict[str, Any]:
    """Mock position data."""
    return {
        "ts_code": "000001.SZ",
        "name": "平安银行",
        "quantity": 500,
        "avg_cost": 12.00,
        "current_price": 12.50,
        "market_value": 6250.00,
        "unrealized_pnl": 250.00,
        "pnl_pct": 4.17,
    }


# ============================================================
#  Mock MiniQMT Fixtures
# ============================================================


@pytest.fixture
def mock_miniqmt_connector():
    """Mock MiniQMT connector with simulated responses."""
    from unittest.mock import AsyncMock

    connector = AsyncMock()
    connector.connect = AsyncMock(return_value=True)
    connector.disconnect = AsyncMock()
    connector.is_connected = MagicMock(return_value=True)
    connector.buy = AsyncMock(
        return_value={
            "order_id": "ord_mock_001",
            "status": "SUBMITTED",
        }
    )
    connector.sell = AsyncMock(
        return_value={
            "order_id": "ord_mock_002",
            "status": "SUBMITTED",
        }
    )
    connector.cancel_order = AsyncMock(return_value=True)
    connector.get_positions = AsyncMock(return_value=[])
    connector.get_balance = AsyncMock(return_value={"available": 30000.00})
    return connector


# ============================================================
#  Generic Mock Fixtures
# ============================================================


@pytest.fixture
def mock_db_session():
    """Mock SQLAlchemy async session."""
    session = AsyncMock()
    session.commit = AsyncMock()
    session.rollback = AsyncMock()
    session.close = AsyncMock()
    return session
