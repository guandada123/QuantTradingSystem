"""Stock Insight API 请求/响应模型。"""

from typing import Any

from pydantic import BaseModel, Field


class ScanRequest(BaseModel):
    """扫描请求模型"""

    scan_type: str = Field(
        default="mainboard",
        description="扫描类型: mainboard(主板精选), rational(理性10选股), ml(ML增强扫描)",
    )
    top_n: int = Field(default=10, ge=1, le=50, description="返回股票数量")
    owned_codes: list[str] | None = Field(default=None, description="已持仓代码列表")
    mode: str | None = Field(
        default="mainboard", description="ML扫描模式: mainboard(主板)或all(全市场)"
    )


class ScanResult(BaseModel):
    """扫描结果模型"""

    scan_id: str = Field(description="扫描任务ID")
    scan_type: str = Field(description="扫描类型")
    status: str = Field(description="状态: pending/running/completed/failed")
    created_at: str = Field(description="创建时间")
    completed_at: str | None = Field(default=None, description="完成时间")
    total_stocks: int | None = Field(default=0, description="选中股票数量")
    stocks: list[dict[str, Any]] | None = Field(default=None, description="股票列表")
    error: str | None = Field(default=None, description="错误信息")


class LatestResult(BaseModel):
    """最新结果模型"""

    scan_type: str = Field(description="扫描类型")
    timestamp: str = Field(description="结果时间")
    stocks: list[dict[str, Any]] = Field(description="股票列表")
    total: int = Field(description="股票数量")
