"""
持仓管理器（门面）
持仓开仓、平仓、价格更新、盈亏计算、累计盈亏汇总

实现拆分至：
- position_trader.py：开仓/平仓写操作
- position_admin.py：持仓查询、批量价格刷新、已实现盈亏汇总
公共构造参数与实例方法保持不变，外部导入路径 services.position_manager.PositionManager 不变。
"""

from typing import Any

from core.constants import DEFAULT_ACCOUNT_ID
from sqlalchemy.orm import Session

from .position_admin import PositionAdmin
from .position_trader import PositionTrader


class PositionManager:
    """持仓管理器"""

    def __init__(
        self,
        db: Session,
        account_id: str = DEFAULT_ACCOUNT_ID,
        commission_rate: float = 0.0003,
        min_commission: float = 5.0,
        tax_rate: float = 0.001,
    ):
        self.db = db
        self.account_id = account_id
        self.commission_rate = commission_rate  # 佣金率（万3）
        self.min_commission = min_commission  # 最低佣金5元
        self.tax_rate = tax_rate  # 千1印花税（仅卖出）
        self._trader = PositionTrader(
            db,
            account_id=account_id,
            commission_rate=commission_rate,
            min_commission=min_commission,
            tax_rate=tax_rate,
        )
        self._admin = PositionAdmin(db, account_id=account_id)

    def open_position(
        self,
        ts_code: str,
        quantity: int,
        price: float,
        direction: str = "LONG",
        strategy_name: str | None = None,
    ) -> dict[str, Any]:
        """开仓/加仓"""
        return self._trader.open_position(
            ts_code=ts_code,
            quantity=quantity,
            price=price,
            direction=direction,
            strategy_name=strategy_name,
        )

    def close_position(
        self, ts_code: str, quantity: int, price: float, record_trade: bool = True
    ) -> dict[str, Any]:
        """平仓/减仓"""
        return self._trader.close_position(
            ts_code=ts_code, quantity=quantity, price=price, record_trade=record_trade
        )

    def get_positions(self) -> list[dict[str, Any]]:
        """获取所有持仓"""
        return self._admin.get_positions()

    def update_position_prices(self, price_map: dict[str, float]) -> dict[str, Any]:
        """批量更新持仓价格"""
        return self._admin.update_position_prices(price_map)

    def get_realized_pnl_summary(self) -> dict[str, Any]:
        """汇总本账户数据库当日成交"""
        return self._admin.get_realized_pnl_summary()
