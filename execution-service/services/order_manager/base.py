"""OrderManager 基础 mixin：__init__ 属性初始化。"""

from core.constants import DEFAULT_ACCOUNT_ID
from sqlalchemy.orm import Session

from ..order_admin import OrderAdmin
from .contracts import _OrderManagerContract


class _BaseMixin(_OrderManagerContract):
    """属性初始化"""

    def __init__(
        self,
        db: Session,
        commission_rate: float = 0.0003,
        tax_rate: float = 0.001,
        account_id: str = DEFAULT_ACCOUNT_ID,
    ):
        self.db = db
        self.commission_rate = commission_rate  # 佣金率（万3）
        self.tax_rate = tax_rate  # 印花税率（千1，仅卖出）
        self.account_id = account_id
        self.admin = OrderAdmin(db, account_id)  # 查询/摘要委托
