"""回测引擎 Walk-Forward 前进分析 mixin：滚动窗口、网格搜索与单股入口。"""

from __future__ import annotations

import math
import time
from itertools import product

from shared.structured_log import get_logger

from ..param_grids import get_default_param_grid
from .contracts import _BacktestEngineContract
from .models import BacktestConfig, BacktestResult

logger = get_logger("services.backtest_engine_v2")

# Walk-Forward 过拟合比率的「分母下限」（2026-12-25）：
# train_sharpe 绝对值小于此值时 test/train 比值会爆炸（实测 73.59/88.75），该窗口 ratio 不纳入均值。
_WF_MIN_TRAIN_SHARPE: float = 0.05


class _WalkForwardMixin(_BacktestEngineContract):
    """Walk-Forward 验证与网格搜索"""

    def walk_forward(
        self,
        ts_code: str,
        strategy: str,
        train_days: int = 252,
        test_days: int = 63,
        step_days: int = 63,
        param_grid: dict[str, list] | None = None,
    ) -> dict:
        """滚动窗口前进分析（Walk-Forward Analysis）

        1. 训练期：用网格搜索找最优参数
        2. 测试期：用训练期最优参数回测
        3. 滑动 step_days 天重复
        用于检测策略过拟合。

        Args:
            ts_code: 股票代码
            strategy: 策略名称
            train_days: 训练期天数（默认252个交易日≈1年）
            test_days: 测试期天数（默认63个交易日≈1季度）
            step_days: 滑动步长（默认63天）
            param_grid: 参数搜索空间，如 {'ma_fast': [5,10,15], 'ma_slow': [20,30,60]}

        Returns:
            dict 包含：
            - windows: 每个窗口的训练/测试绩效
            - overall_test_return: 所有测试期拼接的总收益
            - overfit_ratio: 过拟合比率（测试期夏普/训练期夏普的均值）
        """
        t0 = time.monotonic()
        # 2026-12-17 修复：窗口参数必须为正整数（引擎层兜底，API 层另有 Pydantic 校验）。
        # 原来 step_days=0 → 下方 `// step_days` 抛 ZeroDivisionError；负 step_days →
        # while 条件恒真 + 每次 offset 减小 → IndexError/死循环。
        if train_days <= 0 or test_days <= 0 or step_days <= 0:
            logger.warning(
                "BacktestEngine: Walk-Forward 参数非法",
                ts_code=ts_code,
                strategy=strategy,
                train_days=train_days,
                test_days=test_days,
                step_days=step_days,
            )
            return {
                "error": "窗口参数必须为正整数（train_days/test_days/step_days）",
                "windows": [],
            }

        # 获取数据
        data = self.fetch_market_data(ts_code, self.config.start_date, self.config.end_date)
        if not data:
            logger.warning(
                "BacktestEngine: Walk-Forward 无数据",
                ts_code=ts_code,
                strategy=strategy,
            )
            return {"error": "无数据", "windows": []}

        # 2026-12-17：测试窗重叠保护。step_days < test_days 时相邻测试期有交集，
        # 而 overall_test_return 是逐窗收益连乘 → 重叠段被重复计入（同一段行情
        # 算两次涨跌），实测 480 根数据：step=60/test=90 → -0.1171，
        # step=90/test=90（不重叠）→ -0.0697。overlap=True 时改用「仅不重叠窗
        # 连乘」的保守口径并显式标注，不再给出被放大的收益。
        overlap = step_days < test_days

        if param_grid is None:
            param_grid = self._default_param_grid(strategy)

        total_len = len(data)
        windows = []
        offset = 0

        max_windows = (total_len - train_days) // step_days
        logger.info(
            "BacktestEngine: Walk-Forward 开始",
            ts_code=ts_code,
            strategy=strategy,
            total_days=total_len,
            train_days=train_days,
            test_days=test_days,
            step_days=step_days,
            estimated_windows=max(0, max_windows),
        )

        while offset + train_days + test_days <= total_len:
            train_data = data[offset : offset + train_days]
            test_data = data[offset + train_days : offset + train_days + test_days]

            # 训练期：网格搜索
            best_params, best_train_sharpe = self._grid_search(
                ts_code, strategy, train_data, param_grid
            )

            # 训练期最优参数的收益（2026-12-17 补：API 一直在读 train_return，但引擎
            # 从未返回该字段 → 序列化时恒为 0）。用最优参数在训练期回测一次取得。
            train_result = self._run_single(ts_code, strategy, train_data, best_params)

            # 测试期：用最优参数回测
            test_result = self._run_single(ts_code, strategy, test_data, best_params)

            windows.append(
                {
                    "train_start": train_data[0]["trade_date"],
                    "train_end": train_data[-1]["trade_date"],
                    "test_start": test_data[0]["trade_date"],
                    "test_end": test_data[-1]["trade_date"],
                    "best_params": best_params,
                    "train_sharpe": best_train_sharpe,
                    "train_return": train_result.total_return,
                    "test_sharpe": test_result.sharpe_ratio,
                    "test_return": test_result.total_return,
                    "test_max_dd": test_result.max_drawdown,
                }
            )

            logger.debug(
                "BacktestEngine: Walk-Forward 窗口完成",
                window_idx=len(windows),
                best_params=str(best_params),
                train_sharpe=round(best_train_sharpe, 4),
                test_sharpe=round(test_result.sharpe_ratio, 4),
                test_return=round(test_result.total_return, 4),
            )

            offset += step_days

        # 汇总
        if windows:
            # 重叠窗口保护：只取测试期互不重叠的子集算复合收益（跨窗口重叠段不再重复计）
            for w in windows:
                w["overlaps_prev"] = bool(w.get("overlaps_prev", False))
            if overlap:
                used: list[dict] = []
                for w in windows:
                    w["overlaps_prev"] = False
                    if used and w["test_start"] <= used[-1]["test_end"]:
                        w["overlaps_prev"] = True
                        continue
                    used.append(w)
            else:
                used = windows
            overall_test_return = 1.0
            for w in used:
                overall_test_return *= 1 + w["test_return"]
            overall_test_return -= 1.0
            overall_window_count = len(used)

            # 过拟合比率
            # 2026-12-25 修复（审计遗留 · 比值爆炸）：train_sharpe 趋近 0 时
            # test_sharpe / train_sharpe 会飙到几十上百（实测 ratio=73.59 / 88.75），
            # 表示「训练期本来就没优势」而非「样本外保持得好」→ 该窗口的 ratio 无意义。
            # 用 |train_sharpe| < EPS 跳过；全部窗口被跳过 → ratios 空 → overfit_ratio=0.0
            # （0.0 < WF_MIN_OVERFIT_RATIO 0.5 → 判不可信，安全侧）。
            # eps 取 0.05：2026-12-25 实测 230 个训练夏普中 |x|<0.05 有 12 个（5.2%）。
            ratios = []
            for w in windows:
                if abs(w["train_sharpe"]) >= _WF_MIN_TRAIN_SHARPE:
                    ratios.append(w["test_sharpe"] / w["train_sharpe"])
            overfit_ratio = sum(ratios) / len(ratios) if ratios else 0.0
        else:
            overall_test_return = 0.0
            overfit_ratio = 0.0
            overall_window_count = 0

        duration_ms = (time.monotonic() - t0) * 1000
        logger.info(
            "BacktestEngine: Walk-Forward 完成",
            ts_code=ts_code,
            strategy=strategy,
            windows=len(windows),
            overall_window_count=overall_window_count,
            overlap=overlap,
            overall_test_return=round(overall_test_return, 4),
            overfit_ratio=round(overfit_ratio, 4),
            duration_ms=round(duration_ms, 1),
        )

        return {
            "windows": windows,
            "overall_test_return": overall_test_return,
            "overfit_ratio": overfit_ratio,
            "num_windows": len(windows),
            "overlaps": overlap,
            "overall_window_count": overall_window_count,
        }

    def _default_param_grid(self, strategy: str) -> dict[str, list]:
        """获取策略的默认参数搜索空间（委托至 param_grids 模块）

        Args:
            strategy: 策略名称

        Returns:
            参数网格字典
        """
        return get_default_param_grid(strategy)

    def _grid_search(
        self, ts_code: str, strategy: str, data: list[dict], param_grid: dict[str, list]
    ) -> tuple[dict, float]:
        """网格搜索最优参数

        Args:
            ts_code: 股票代码
            strategy: 策略名称
            data: 训练数据
            param_grid: 参数搜索空间

        Returns:
            (最优参数字典, 最优夏普比率)
        """
        if not param_grid:
            return {}, 0.0

        keys = list(param_grid.keys())
        values = list(param_grid.values())

        # 计算总组合数
        total_combos = 1
        for v in values:
            total_combos *= len(v)

        logger.debug(
            "BacktestEngine: 网格搜索开始",
            ts_code=ts_code,
            strategy=strategy,
            train_days=len(data),
            param_keys=",".join(keys),
            param_combos=total_combos,
        )

        best_sharpe = -float("inf")
        best_params = {}
        best_traded_sharpe = -float("inf")
        best_traded_params = {}

        for combo in product(*values):
            params = dict(zip(keys, combo))
            # 过滤无效参数组合（如 ma_fast >= ma_slow）
            if strategy == "ma-cross" and params.get("ma_fast", 0) >= params.get("ma_slow", 1):
                continue

            result = self._run_single(ts_code, strategy, data, params)
            if result.sharpe_ratio > best_sharpe:
                best_sharpe = result.sharpe_ratio
                best_params = params
            # 2026-12-17 修复：零成交组合 sharpe=0.0 会盖过「真交易但亏钱」的组合
            # （sharpe<0），导致 4/6 窗口选到"不交易"——样本外收益恒为 0。
            # 有成交的组合优先；若全网格零成交，再回退到原始 best。
            if result.total_trades > 0 and result.sharpe_ratio > best_traded_sharpe:
                best_traded_sharpe = result.sharpe_ratio
                best_traded_params = params

        if best_traded_params:
            best_params, best_sharpe = best_traded_params, best_traded_sharpe

        # 2026-12-17 修复：网格全部被过滤（如 ma_fast>=ma_slow 全不合法）时循环一次
        # 都不执行 → best_sharpe 仍是初始值 -inf，会写进 windows["train_sharpe"]
        # 并经 API 序列化成非标准 JSON `-Infinity`（strict JSON 解析失败）。
        # 同时把非有限值（nan/inf）归零：没有合法候选 = 「无最优 sharpe」= 0.0。
        if not math.isfinite(best_sharpe):
            best_sharpe = 0.0
            best_params = {}

        logger.info(
            "BacktestEngine: 网格搜索完成",
            ts_code=ts_code,
            strategy=strategy,
            param_combos=total_combos,
            best_sharpe=round(best_sharpe, 4),
            best_params=str(best_params),
        )

        return best_params, best_sharpe

    def _run_single(
        self, ts_code: str, strategy: str, data: list[dict], params: dict
    ) -> BacktestResult:
        """对单只股票单策略运行简单回测（用于网格搜索）

        Args:
            ts_code: 股票代码
            strategy: 策略名称
            data: 行情数据
            params: 策略参数（None 或空字典时自动查找个股最优参数）

        Returns:
            BacktestResult
        """
        # 自动解析个股最优参数
        if not params:
            from ..param_grids import get_stock_params

            params = get_stock_params(ts_code, strategy) or {}

        # 创建临时引擎实例避免污染主引擎状态
        # 2026-12-17 修复：原只传 12 个字段，漏了 enable_suspend_guard / risk_free_rate /
        # regime_* 6 项 → walk_forward 内部单窗口回测与主引擎 run() 同数据不同口径
        # （实测主引擎 regime_filter=True：-0.0313 vs 临时引擎 -0.1126）。
        # position_size / max_positions 仍按「单股全仓」语义覆盖。
        temp_config = BacktestConfig(
            ts_codes=[ts_code],
            strategies=[strategy],
            start_date=data[0]["trade_date"] if data else "",
            end_date=data[-1]["trade_date"] if data else "",
            initial_cash=self.config.initial_cash,
            slippage=self.config.slippage,
            commission_rate=self.config.commission_rate,
            stamp_tax=self.config.stamp_tax,
            enable_t1=self.config.enable_t1,
            enable_limit=self.config.enable_limit,
            enable_suspend_guard=self.config.enable_suspend_guard,
            benchmark=self.config.benchmark,
            position_size=1.0,  # 单只股票回测不限仓位
            max_positions=1,
            risk_free_rate=self.config.risk_free_rate,
            regime_filter=self.config.regime_filter,
            regime_per_stock=self.config.regime_per_stock,
            regime_ma_fast=self.config.regime_ma_fast,
            regime_ma_slow=self.config.regime_ma_slow,
            regime_adx_threshold=self.config.regime_adx_threshold,
        )
        from . import EnhancedBacktestEngine

        temp_engine = EnhancedBacktestEngine(temp_config)
        return temp_engine.run(
            data={ts_code: data}, benchmark_data=[], strategy_params={strategy: params}
        )

    def run_single_stock(
        self,
        ts_code: str,
        strategy: str,
        data: list[dict] | None = None,
        params: dict | None = None,
    ) -> BacktestResult:
        """单只股票单策略回测的便捷入口

        Args:
            ts_code: 股票代码
            strategy: 策略名称
            data: 行情数据列表，为 None 时自动获取
            params: 策略参数

        Returns:
            BacktestResult
        """
        self.config.ts_codes = [ts_code]
        self.config.strategies = [strategy]
        self.config.position_size = 1.0
        self.config.max_positions = 1

        data_dict = None
        if data is not None:
            data_dict = {ts_code: data}

        strategy_params = {strategy: params} if params else None
        return self.run(data=data_dict, strategy_params=strategy_params)
