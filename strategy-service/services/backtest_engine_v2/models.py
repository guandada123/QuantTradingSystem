"""回测引擎数据模型：配置、交易记录与回测结果。"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field


@dataclass
class BacktestConfig:
    """回测配置"""

    ts_codes: list[str] = field(default_factory=lambda: ["000001.SZ"])
    strategies: list[str] = field(default_factory=lambda: ["ma-cross"])
    start_date: str = "20200101"
    end_date: str = "20241231"
    initial_cash: float = 100000.0
    slippage: float = 0.001  # 滑点 0.1%
    commission_rate: float = 0.00025  # 佣金万2.5
    stamp_tax: float = 0.001  # 印花税千1(仅卖出)
    enable_t1: bool = True  # T+1限制
    enable_limit: bool = True  # 涨跌停限制
    # 停牌/无成交日护栏（2026-10-24，disc-20261013-02）：
    #   数据层事实——腾讯 qfq 日K在停牌日通常**不返回该行**（由 `if ts_code not in day_data`
    #   跳过，已正确处理）；但若返回了，volume 会是 0。此前 engine 只看涨跌停、
    #   不看 volume，于是停牌日仍可能按"前收价"生成成交 → 收益曲线跳变（幽灵订单）。
    enable_suspend_guard: bool = True
    benchmark: str = "000300.SH"  # 基准指数
    position_size: float = 0.3  # 单只股票最大仓位30%
    max_positions: int = 5  # 最大持仓数
    risk_free_rate: float = 0.02  # 无风险利率
    # L1 市场状态过滤（v2.3 新增）
    regime_filter: bool = False  # 是否启用市场状态过滤
    regime_per_stock: bool = False  # True=按个股判定, False=按基准指数判定
    regime_ma_fast: int = 50  # 快速均线
    regime_ma_slow: int = 200  # 慢速均线
    regime_adx_threshold: float = 22.0  # ADX 趋势强度阈值


@dataclass
class TradeRecord:
    """交易记录"""

    date: str
    ts_code: str
    direction: str  # BUY / SELL
    price: float
    quantity: int
    amount: float
    slippage_cost: float
    commission: float
    tax: float
    pnl: float = 0.0
    hold_days: int = 0


@dataclass
class BacktestResult:
    """增强回测结果"""

    # 基础指标
    total_return: float = 0.0
    annual_return: float = 0.0
    sharpe_ratio: float = 0.0
    max_drawdown: float = 0.0
    win_rate: float = 0.0
    profit_factor: float = 0.0
    # 增强指标
    calmar_ratio: float = 0.0
    sortino_ratio: float = 0.0
    information_ratio: float = 0.0
    alpha: float = 0.0
    beta: float = 0.0
    volatility: float = 0.0
    turnover_rate: float = 0.0
    # 时间序列
    equity_curve: list[dict] = field(default_factory=list)
    monthly_returns: list[dict] = field(default_factory=list)
    # 交易明细
    trades: list[TradeRecord] = field(default_factory=list)
    # 对比数据
    benchmark_return: float = 0.0
    excess_return: float = 0.0
    # 元信息
    total_trades: int = 0
    winning_trades: int = 0
    losing_trades: int = 0
    avg_hold_days: float = 0.0
    backtest_id: str = field(default_factory=lambda: str(uuid.uuid4())[:8])
    # 账本自检（3-6）：独立 Decimal 重算对账结果（每次 run 自动填充）
    ledger_reconciliation: dict = field(default_factory=dict)
