"""回测 API 请求模型（Pydantic 参数校验）。"""

import re
from datetime import datetime

from models.enums import StrategyName
from pydantic import BaseModel, ConfigDict, Field, field_validator


class BacktestRequestBase(BaseModel):
    """回测请求基类 — 共享字段与校验器，消除 Pydantic DRY 重复"""

    model_config = ConfigDict(validate_default=True)

    ts_code: str = Field(default="", description="股票代码")
    strategy: StrategyName = Field(default=StrategyName.MA_CROSS, description="策略名称")
    start_date: str = Field(default="", description="起始日期 YYYY-MM-DD")
    end_date: str = Field(default="", description="结束日期 YYYY-MM-DD")
    initial_cash: float | None = Field(default=None, description="初始资金")
    cash: float | None = Field(default=None, description="初始资金（兼容旧字段）")
    params: dict = Field(default_factory=dict, description="策略参数 {slippage, commission_rate}")
    benchmark: str = Field(default="000300.SH", description="基准指数")

    @field_validator("ts_code")
    @classmethod
    def validate_ts_code(cls, v: str) -> str:
        if not v:
            raise ValueError("请提供股票代码 ts_code")
        v = v.strip()
        if not re.fullmatch(r"[0-9]{6}\.(SH|SZ|BJ)", v):
            raise ValueError(f"代码格式无效: {v}，应为 000001.SZ / 600000.SH / 430047.BJ")
        return v

    @field_validator("start_date", "end_date")
    @classmethod
    def validate_dates(cls, v: str) -> str:
        stripped = v.replace("-", "")
        if not stripped or len(stripped) != 8:
            raise ValueError(f"日期格式无效: {v}，应为 YYYY-MM-DD")
        try:
            datetime.strptime(stripped, "%Y%m%d")
        except ValueError as _exc:
            raise ValueError(f"日期格式无效: {v}") from _exc
        return stripped

    @field_validator("benchmark")
    @classmethod
    def validate_benchmark(cls, v: str) -> str:
        if not re.fullmatch(r"[0-9]{6}\.(SH|SZ|BJ)", v.strip()):
            raise ValueError(f"基准代码格式无效: {v}")
        return v.strip()


class BacktestRunRequest(BacktestRequestBase):
    """回测执行请求参数"""

    strategies: list[StrategyName] | None = Field(default=None, description="策略列表（多值）")


class WalkForwardRequest(BacktestRequestBase):
    """Walk-Forward 请求参数"""

    # 2026-12-17 修复：三个窗口参数原来无任何范围约束 → step_days=0 让
    # walk_forward 抛 ZeroDivisionError、负值进 while 循环后 IndexError；
    # API 只回笼统「执行失败」。加 gt=0 由 Pydantic 前置拒绝并给明确提示。
    train_days: int = Field(default=126, gt=0, description="训练期天数")
    test_days: int = Field(default=42, gt=0, description="测试期天数")
    step_days: int = Field(default=42, gt=0, description="滑动步长")
    param_grid: dict[str, list] | None = Field(
        default=None, description="自定义参数搜索空间，不传则使用默认网格"
    )
