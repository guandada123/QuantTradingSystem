"""回测口径版本与旧产物失效判定（A5，2026-12-18）。

背景：2026-12-18 修复了 V2 引擎两处时序缺陷（A2/F1：signal[t] 同 bar 收盘成交 →
下一根可交易 bar 开盘价成交；A3/F2：期末 force 清仓绕过 T+1/停牌/跌停 + 净值
cost_price 兜底）。此前写入 DB 的 backtest_results（54 行）与 backtest_reports（97 行）
以及个股最优参数（stock_vwm_params.json / stock_bbr_params.json）都按旧口径生成，
不能与新口径结果混用或直接比较。

约束：不 UPDATE/DELETE 旧数据行（旧结果保档、只读），在读写两端用版本值区分：

  - 新结果（ResultPersistence）写入 strategy_version = ENGINE_SEMANTICS_VERSION ("2.1")
  - 读取（backtest_repo._result_to_dict）附加：
      is_current_semantics: bool
      invalidated_reason: str | None
    旧行（"1.0"/"2.0"/空）→ is_current_semantics=False，
    invalidated_reason="legacy_execution_timing_pre_a2_a3"
  - 报告（report_service）新生成时在 summary 写入 engine_semantics_version；
    既有 97 行无该字段 → 视为旧口径历史报告（只读归档，不重写）
  - 个股参数状态见 param_grids.get_stock_params_status() 与 stock_params_manifest.json
"""

from __future__ import annotations

ENGINE_SEMANTICS_VERSION = "2.1"
LEGACY_SEMANTICS_VERSIONS = frozenset({"1.0", "2.0"})
LEGACY_INVALIDATION_REASON = "legacy_execution_timing_pre_a2_a3"


def is_current_semantics(version: str | None) -> bool:
    """只有 ENGINE_SEMANTICS_VERSION 是当前口径；旧值/空值/未知值一律 False（fail-closed）。"""
    return version == ENGINE_SEMANTICS_VERSION


def invalidated_reason(version: str | None) -> str | None:
    """当前口径返回 None；旧口径/未知口径返回失效原因。"""
    if is_current_semantics(version):
        return None
    if version is None or version in LEGACY_SEMANTICS_VERSIONS:
        return LEGACY_INVALIDATION_REASON
    return "unknown_semantics_version"
