"""OrderManager 查询 mixin：订单/摘要查询与 STOP 条件单委托。"""

from typing import Any

from sqlalchemy import text

from ..order_stop import StopOrderProcessor
from .contracts import _OrderManagerContract


class _QueriesMixin(_OrderManagerContract):
    """订单/摘要查询与 STOP 条件单委托"""

    # ==================== 查询/摘要 — 委托给 OrderAdmin ====================

    def get_order(self, order_id: str) -> dict[str, Any] | None:
        """从DB查询单个订单 — 委托 order_admin"""
        return self.admin.get_order(order_id)

    def list_orders(self, status: str | None = None, limit: int = 20) -> list[dict[str, Any]]:
        """从DB查询订单列表 — 委托 order_admin"""
        return self.admin.list_orders(status, limit)

    def get_daily_summary(self) -> dict[str, Any]:
        """获取当日交易摘要 — 委托 order_admin"""
        return self.admin.get_daily_summary()

    async def send_daily_summary(self):
        """发送每日摘要到飞书 — 委托 order_admin"""
        await self.admin.send_daily_summary()

    def _update_order_status(self, order_id: str, status: str, error_message: str | None = None):
        """内部方法：更新订单状态"""
        params = {"status": status, "oid": order_id, "aid": self.account_id}
        sql = "UPDATE orders SET status = :status, updated_at = CURRENT_TIMESTAMP"
        if error_message:
            sql += ", error_message = :err"
            params["err"] = error_message
        sql += " WHERE order_id = :oid AND account_id = :aid"
        self.db.execute(text(sql), params)
        self.db.commit()

    # ─────────────────── STOP 条件单 — 委托 StopOrderProcessor ───────────

    @property
    def _stop_processor(self) -> StopOrderProcessor:
        """惰性初始化 STOP 处理器"""
        if not hasattr(self, "__stop_proc"):
            self.__stop_proc = StopOrderProcessor(
                db=self.db,
                account_id=self.account_id,
                execute_order_fn=self.execute_order,
            )
        return self.__stop_proc

    def check_stop_orders(self, price_map: dict[str, float]) -> list[dict[str, Any]]:
        """委托 StopOrderProcessor 扫描 STOP 条件单"""
        return self._stop_processor.check_stop_orders(price_map)

    def cancel_expired_orders(self) -> int:
        """委托 StopOrderProcessor 取消过期订单"""
        return self._stop_processor.cancel_expired_orders()
