"""OrderManager 跨 mixin 成员契约。

各 mixin 只实现自己那部分逻辑，但运行期通过 ``self`` 互调同一对象的其它方法。
这里集中声明跨 mixin 调用到的成员签名，供类型检查（mypy）识别；运行期均由对应
mixin 或门面类 ``OrderManager`` 覆盖，不会执行到 ``raise NotImplementedError``。
"""

from typing import Any

from sqlalchemy.orm import Session

from ..order_admin import OrderAdmin
from ..order_stop import StopOrderProcessor


class _OrderManagerContract:
    """跨 mixin 成员声明（仅用于类型检查，运行时由 OrderManager 覆盖）"""

    # 由 _BaseMixin.__init__ 赋值
    db: Session
    commission_rate: float
    tax_rate: float
    account_id: str
    admin: OrderAdmin

    def _update_order_status(
        self, order_id: str, status: str, error_message: str | None = None
    ) -> None:
        raise NotImplementedError

    def _reject_order(
        self,
        order_id: str,
        ts_code: str,
        direction: str,
        price: float,
        quantity: int,
        reason: str,
    ) -> dict[str, Any]:
        raise NotImplementedError

    def _execute_buy(
        self,
        ts_code: str,
        price: float,
        quantity: int,
        trade_amount: float,
        commission: float,
        available_cash: float,
    ) -> None:
        raise NotImplementedError

    def _execute_sell(
        self,
        ts_code: str,
        price: float,
        quantity: int,
        trade_amount: float,
        commission: float,
        tax_amount: float,
        available_cash: float,
    ) -> None:
        raise NotImplementedError

    def execute_order(self, order_id: str) -> dict[str, Any]:
        raise NotImplementedError

    @property
    def _stop_processor(self) -> StopOrderProcessor:
        raise NotImplementedError
