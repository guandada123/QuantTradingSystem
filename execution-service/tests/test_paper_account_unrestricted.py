"""模拟盘账户最高授权（2026-12-21）：SIM_001 免交易时段检查与风控前置；REAL_001 照旧。"""

from __future__ import annotations

import asyncio
import os
import sys
from unittest.mock import MagicMock

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from api import orders as orders_api
from api.orders import OrderRequest
from core.constants import SIMULATION_ACCOUNT_ID
from services import order_validator
from services.order_manager import OrderManager


class _FakeOrder:
    def __init__(self, order_id: str = "ORD_FAKE_1") -> None:
        self.order_id = order_id
        self.status = MagicMock()
        self.status.value = "FILLED"


class _FakeMgr:
    def create_order(self, **kwargs):  # noqa: ARG002
        return _FakeOrder()

    def execute_order(self, order_id: str) -> dict:
        return {"success": True, "order_id": order_id, "trade_id": "TRD_FAKE"}


@pytest.fixture
def off_hours(monkeypatch):
    # 注意：其它测试模块会在 import 时改写 settings 对象/重载 core.config，
    # 这里直接改 creation 实际引用的 settings（与 core.config.settings 可能已不是同一对象）。
    from services.order_manager import creation as creation_mod

    monkeypatch.setattr(creation_mod.settings, "ALLOW_OFF_HOURS_TRADING", False)
    monkeypatch.setattr(
        order_validator,
        "check_trading_hours",
        lambda now=None: "非交易时间，当前: 07:46",
    )


def test_sim_account_allows_order_outside_trading_hours(off_hours):
    db = MagicMock()
    mgr = OrderManager(db=db, account_id=SIMULATION_ACCOUNT_ID)
    order = mgr.create_order(
        ts_code="002338.SZ", direction="BUY", order_type="LIMIT", price=20.0, quantity=100
    )
    assert order.ts_code == "002338.SZ"
    assert order.quantity == 100
    db.commit.assert_called()


def test_real_account_still_blocked_outside_trading_hours(off_hours):
    db = MagicMock()
    mgr = OrderManager(db=db, account_id="REAL_001")
    with pytest.raises(ValueError, match="非交易时间"):
        mgr.create_order(
            ts_code="002338.SZ", direction="BUY", order_type="LIMIT", price=20.0, quantity=100
        )


def test_sim_account_skips_risk_precheck_on_submit(monkeypatch):
    risk_calls = []
    monkeypatch.setattr(
        orders_api,
        "_do_risk_check",
        lambda ctrl, req: risk_calls.append(req) or {"code": -1, "message": "风控拦截"},
    )
    monkeypatch.setattr(
        orders_api, "_build_order_mgr", lambda db, account_id="REAL_001": _FakeMgr()
    )
    req = OrderRequest(
        account_id="SIM_001", ts_code="002338.SZ", direction="BUY", price=20.0, quantity=10000
    )
    resp = asyncio.run(orders_api.submit_order(req, db=MagicMock()))
    assert risk_calls == []
    assert resp["success"] is True
    assert resp["data"]["status"] == "FILLED"


def test_real_account_still_runs_risk_precheck_on_submit(monkeypatch):
    risk_calls = []
    monkeypatch.setattr(
        orders_api,
        "_do_risk_check",
        lambda ctrl, req: (
            risk_calls.append(req)
            or {"code": -1, "message": "风控拦截", "data": {"allowed": False}}
        ),
    )
    monkeypatch.setattr(
        orders_api, "_build_order_mgr", lambda db, account_id="REAL_001": _FakeMgr()
    )
    req = OrderRequest(
        account_id="REAL_001", ts_code="002338.SZ", direction="BUY", price=20.0, quantity=10000
    )
    resp = asyncio.run(orders_api.submit_order(req, db=MagicMock()))
    assert len(risk_calls) == 1
    assert resp["code"] == -1
    assert resp["message"] == "风控拦截"


def test_sim_account_skips_risk_precheck_on_create(monkeypatch):
    risk_calls = []
    monkeypatch.setattr(
        orders_api,
        "_do_risk_check",
        lambda ctrl, req: risk_calls.append(req) or {"code": -1, "message": "风控拦截"},
    )
    monkeypatch.setattr(
        orders_api, "_build_order_mgr", lambda db, account_id="REAL_001": _FakeMgr()
    )
    req = OrderRequest(
        account_id="SIM_001", ts_code="002338.SZ", direction="BUY", price=20.0, quantity=10000
    )
    resp = asyncio.run(orders_api.create_order(req, db=MagicMock()))
    assert risk_calls == []
    assert resp["code"] == 0
    assert resp["data"]["order_id"] == "ORD_FAKE_1"
