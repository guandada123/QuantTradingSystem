"""RiskController 基础 mixin：__init__ 属性初始化。"""

from core.constants import DEFAULT_ACCOUNT_ID
from sqlalchemy.orm import Session

from .contracts import _RiskControllerContract


class _BaseMixin(_RiskControllerContract):
    """属性初始化"""

    def __init__(
        self,
        db: Session | None = None,
        max_position_ratio: float = 0.30,
        max_total_positions: int = 3,
        stop_loss_ratio: float = 0.08,
        take_profit_ratio: float = 0.30,
        max_daily_loss: float = 0.05,
        account_id: str = DEFAULT_ACCOUNT_ID,
    ):
        self.db = db
        self.max_position_ratio = max_position_ratio
        self.max_total_positions = max_total_positions
        self.stop_loss_ratio = stop_loss_ratio
        self.take_profit_ratio = take_profit_ratio
        self.max_daily_loss = max_daily_loss
        self.account_id = account_id
