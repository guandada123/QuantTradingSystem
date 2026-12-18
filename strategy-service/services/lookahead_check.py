"""策略信号未来函数（lookahead）自动检测工具（3-3，2026-12-18）。

职责边界：只检测「函数输出是否依赖未来数据」——第 i 个输出只能依赖输入序列
第 0..i 项。**不覆盖**撮合时点问题（A2 已单独修复信号日 close 成交）。

检测方法（确定性、无需外部分布假设）：

1. 截断一致性（truncation）：对完整序列的前缀 k 单独调用函数，要求
   `full[:k] == prefix(k)`（长度一致、逐项一致）。能抓住「用最后一行当当前值」、
   「按全序列长度算窗口」等实现。
2. 未来数据扰动（future perturbation）：固定前缀 k，把 k 之后的数据大幅改值，
   要求前 k 个输出完全不变。能抓住「长度一致但读取未来值/全序列统计量」的实现。

`check_recursive` 面向递归型 `list[float] -> list[float]` 指标/信号函数；
`check_lookahead` 面向 `list[dict] -> list[int|float]` 策略函数；
`assert_no_lookahead` 在发现违例时抛 AssertionError（供回归测试使用）。
`STRATEGY_SERIES_SPECS` / `build_strategy_adapters` 为 12 个策略的
`list[float]`（低层信号函数）与 `list[dict]`（`generate_signals` 门面）签名提供适配层。
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

from services.signals import generate_signals
from services.signals.oscillator import _signal_bollinger, _signal_kdj, _signal_rsi
from services.signals.trend import _signal_adx, _signal_breakout, _signal_ma_cross, _signal_macd
from services.signals.volatility import _signal_vbm, _signal_vpb
from services.signals.volume import _signal_obv, _signal_vwm

# 每个策略的低层信号函数与从 bar(dict) 提取的 list[float] 入参字段顺序。
# combo-vwm-bbr 原生签名就是 list[dict]，映射为 None（走 dict 适配）。
STRATEGY_SERIES_SPECS: dict[str, tuple[Callable[..., list[int]], tuple[str, ...]] | None] = {
    "ma-cross": (_signal_ma_cross, ("close",)),
    "breakout": (_signal_breakout, ("close", "high")),
    "rsi": (_signal_rsi, ("close",)),
    "macd": (_signal_macd, ("close",)),
    "kdj": (_signal_kdj, ("close", "high", "low")),
    "vwm": (_signal_vwm, ("close", "vol")),
    "bollinger": (_signal_bollinger, ("close",)),
    "adx": (_signal_adx, ("high", "low", "close")),
    "obv": (_signal_obv, ("close", "vol")),
    "vbm": (_signal_vbm, ("close", "high", "low", "vol")),
    "vpb": (_signal_vpb, ("close", "high", "low", "vol")),
    "combo-vwm-bbr": None,
}

PRICE_FIELDS = ("open", "high", "low", "close")


def _approx_equal(a: float, b: float, atol: float, rtol: float) -> bool:
    return abs(a - b) <= atol + rtol * max(abs(a), abs(b))


def _values_equal(a: Any, b: Any, atol: float, rtol: float) -> bool:
    if isinstance(a, int | float) and isinstance(b, int | float):
        if isinstance(a, bool) or isinstance(b, bool):
            return bool(a) == bool(b)
        return _approx_equal(float(a), float(b), atol, rtol)
    return bool(a == b)


def _default_prefixes(n: int, min_prefix: int = 2) -> list[int]:
    points = {
        max(min_prefix, n // 4),
        max(min_prefix, n // 2),
        max(min_prefix, (3 * n) // 4),
        max(min_prefix, n - 1),
    }
    return sorted(k for k in points if min_prefix <= k < n)


def _perturb_bar(row: dict, price_multiplier: float, volume_multiplier: float) -> dict:
    out = dict(row)
    for key in PRICE_FIELDS:
        value = out.get(key)
        if isinstance(value, int | float) and not isinstance(value, bool):
            out[key] = float(value) * price_multiplier
    vol = out.get("vol")
    if isinstance(vol, int | float) and not isinstance(vol, bool):
        out["vol"] = float(vol) * volume_multiplier
    return out


def _compare_outputs(
    *,
    full: Sequence[Any],
    other: Sequence[Any],
    prefix_len: int,
    atol: float,
    rtol: float,
    kind: str,
    max_violations: int,
    violations: list[dict],
) -> None:
    def kind_budget_left() -> bool:
        return sum(1 for v in violations if v["kind"].startswith(kind)) < max_violations

    if len(other) != prefix_len:
        if not kind_budget_left():
            return
        violations.append(
            {
                "kind": f"{kind}_length_mismatch",
                "prefix_len": prefix_len,
                "index": None,
                "full_value": None,
                "observed_value": len(other),
                "detail": f"expected length {prefix_len}, got {len(other)}",
            }
        )
        return
    limit = min(prefix_len, len(full), len(other))
    for idx in range(limit):
        if not kind_budget_left():
            return
        if not _values_equal(full[idx], other[idx], atol, rtol):
            violations.append(
                {
                    "kind": f"{kind}_mismatch",
                    "prefix_len": prefix_len,
                    "index": idx,
                    "full_value": full[idx],
                    "observed_value": other[idx],
                    "detail": f"full[:{prefix_len}][{idx}] changed",
                }
            )


def check_lookahead(
    signal_fn: Callable[[list[dict]], Sequence[int | float]],
    bars: Sequence[dict],
    *,
    prefixes: Sequence[int] | None = None,
    future_price_multiplier: float = 3.0,
    future_volume_multiplier: float = 5.0,
    min_prefix: int = 2,
    atol: float = 1e-9,
    rtol: float = 1e-9,
    max_violations: int = 50,
) -> list[dict]:
    """检查 `list[dict] -> 信号序列` 函数是否存在未来函数；返回违例列表（空=通过）。"""
    rows = [dict(row) for row in bars]
    n = len(rows)
    violations: list[dict] = []
    if n == 0:
        return violations
    full = list(signal_fn([dict(row) for row in rows]))
    if len(full) != n:
        violations.append(
            {
                "kind": "full_length_mismatch",
                "prefix_len": n,
                "index": None,
                "full_value": None,
                "observed_value": len(full),
                "detail": f"expected length {n}, got {len(full)}",
            }
        )
    for k in prefixes if prefixes is not None else _default_prefixes(n, min_prefix):
        if not (min_prefix <= k < n):
            continue
        prefix_rows = [dict(row) for row in rows[:k]]
        truncated = list(signal_fn(prefix_rows))
        _compare_outputs(
            full=full,
            other=truncated,
            prefix_len=k,
            atol=atol,
            rtol=rtol,
            kind="truncation",
            max_violations=max_violations,
            violations=violations,
        )
        perturbed_rows = [dict(row) for row in rows[:k]] + [
            _perturb_bar(row, future_price_multiplier, future_volume_multiplier) for row in rows[k:]
        ]
        perturbed = list(signal_fn(perturbed_rows))
        if len(perturbed) != n:
            violations.append(
                {
                    "kind": "future_perturbation_length_mismatch",
                    "prefix_len": k,
                    "index": None,
                    "full_value": n,
                    "observed_value": len(perturbed),
                    "detail": f"expected length {n}, got {len(perturbed)}",
                }
            )
        else:
            _compare_outputs(
                full=full,
                other=perturbed[:k],
                prefix_len=k,
                atol=atol,
                rtol=rtol,
                kind="future_perturbation",
                max_violations=max_violations,
                violations=violations,
            )
    return violations


def check_recursive(
    fn: Callable[[list[float]], Sequence[float]],
    series: Sequence[float],
    *,
    prefixes: Sequence[int] | None = None,
    future_multiplier: float = 3.0,
    min_prefix: int = 2,
    atol: float = 1e-9,
    rtol: float = 1e-9,
    max_violations: int = 50,
) -> list[dict]:
    """检查递归型 `list[float] -> list[float]` 指标的截断一致性与未来扰动不变性。"""
    values = [float(v) for v in series]
    n = len(values)
    violations: list[dict] = []
    if n == 0:
        return violations
    full = list(fn(list(values)))
    if len(full) != n:
        violations.append(
            {
                "kind": "full_length_mismatch",
                "prefix_len": n,
                "index": None,
                "full_value": None,
                "observed_value": len(full),
                "detail": f"expected length {n}, got {len(full)}",
            }
        )
    for k in prefixes if prefixes is not None else _default_prefixes(n, min_prefix):
        if not (min_prefix <= k < n):
            continue
        truncated = list(fn(values[:k]))
        _compare_outputs(
            full=full,
            other=truncated,
            prefix_len=k,
            atol=atol,
            rtol=rtol,
            kind="recursive_truncation",
            max_violations=max_violations,
            violations=violations,
        )
        perturbed_input = values[:k] + [v * future_multiplier for v in values[k:]]
        perturbed = list(fn(perturbed_input))
        if len(perturbed) != n:
            violations.append(
                {
                    "kind": "recursive_future_length_mismatch",
                    "prefix_len": k,
                    "index": None,
                    "full_value": n,
                    "observed_value": len(perturbed),
                    "detail": f"expected length {n}, got {len(perturbed)}",
                }
            )
        else:
            _compare_outputs(
                full=full,
                other=perturbed[:k],
                prefix_len=k,
                atol=atol,
                rtol=rtol,
                kind="recursive_future_perturbation",
                max_violations=max_violations,
                violations=violations,
            )
    return violations


def assert_no_lookahead(
    signal_fn: Callable[[list[dict]], Sequence[int | float]],
    bars: Sequence[dict],
    *,
    context: str | None = None,
    **kwargs: Any,
) -> None:
    """检测到未来函数时抛 AssertionError；通过时无返回值。"""
    violations = check_lookahead(signal_fn, bars, **kwargs)
    if violations:
        label = context or getattr(signal_fn, "__name__", "<callable>")
        raise AssertionError(
            f"lookahead detected in {label}: {len(violations)} violation(s), first={violations[0]}"
        )


def make_dict_adapter(
    strategy: str, params: dict | None = None
) -> Callable[[list[dict]], list[int]]:
    """适配 `generate_signals(bars, strategy, params)`（list[dict] 签名）。"""
    base_params = dict(params or {})

    def run(bars: list[dict]) -> list[int]:
        return generate_signals(bars, strategy, dict(base_params))

    run.__name__ = f"signal_dict[{strategy}]"
    return run


def make_series_adapter(
    fn: Callable[..., list[int]],
    fields: tuple[str, ...],
    params: dict | None = None,
) -> Callable[[list[dict]], list[int]]:
    """适配低层信号函数（从 bars 提取 list[float] 字段并按顺序传入）。"""
    base_params = dict(params or {})

    def run(bars: list[dict]) -> list[int]:
        args = [[float(row.get(field, 0.0) or 0.0) for row in bars] for field in fields]
        return fn(*args, dict(base_params))

    run.__name__ = f"signal_series[{getattr(fn, '__name__', 'fn')}]"
    return run


def build_strategy_adapters(
    params_by_strategy: dict[str, dict] | None = None,
) -> dict[str, Callable[[list[dict]], list[int]]]:
    """返回 12 个策略的适配器：11 个低层 list[float] 签名 + combo 的 list[dict] 签名。"""
    params_by_strategy = params_by_strategy or {}
    adapters: dict[str, Callable[[list[dict]], list[int]]] = {}
    for strategy, spec in STRATEGY_SERIES_SPECS.items():
        params = params_by_strategy.get(strategy, {})
        if spec is None:
            adapters[strategy] = make_dict_adapter(strategy, params)
        else:
            fn, fields = spec
            adapters[strategy] = make_series_adapter(fn, fields, params)
    return adapters


__all__ = [
    "STRATEGY_SERIES_SPECS",
    "assert_no_lookahead",
    "build_strategy_adapters",
    "check_lookahead",
    "check_recursive",
    "make_dict_adapter",
    "make_series_adapter",
]
