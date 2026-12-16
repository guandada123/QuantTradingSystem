"""RiskController 跨 mixin 成员契约。

各 mixin 只实现自己那部分逻辑，但运行期通过 ``self`` 互调同一对象的其它方法。
这里集中声明跨 mixin 调用到的成员签名，供类型检查（mypy）识别；运行期均由对应
mixin 或门面类 ``RiskController`` 覆盖，不会执行到 ``raise NotImplementedError``。
"""

from typing import Any

from sqlalchemy.orm import Session


class _RiskControllerContract:
    """跨 mixin 成员声明（仅用于类型检查，运行时由 RiskController 覆盖）"""

    # 由 _BaseMixin.__init__ 赋值
    db: Session | None
    max_position_ratio: float
    max_total_positions: int
    stop_loss_ratio: float
    take_profit_ratio: float
    max_daily_loss: float
    account_id: str

    def check_stop_loss(
        self, ts_code: str, cost_price: float, current_price: float
    ) -> dict[str, Any]:
        raise NotImplementedError

    def check_take_profit(
        self, ts_code: str, cost_price: float, current_price: float
    ) -> dict[str, Any]:
        raise NotImplementedError

    def _send_signal_alerts(
        self,
        signal_type: str,
        ts_code: str,
        cost_price: float,
        current_price: float,
        total_quantity: int,
        message: str,
    ) -> None:
        raise NotImplementedError

    def _auto_close_position(
        self, ts_code: str, quantity: int, price: float, label: str
    ) -> dict[str, Any] | None:
        raise NotImplementedError

    def log_risk_event(
        self,
        event_type: str,
        severity: str,
        ts_code: str | None = None,
        description: str | None = None,
        action_taken: str | None = None,
        threshold_value: float | None = None,
        actual_value: float | None = None,
    ):
        raise NotImplementedError

    def _build_result(self, risks: list[str]) -> dict[str, Any]:
        raise NotImplementedError
