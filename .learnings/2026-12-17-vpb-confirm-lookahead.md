# VPB 确认型突破回填信号导致未来函数（2026-12-17）

## 现象

`services/signals/volatility.py::_signal_vpb` 在 `confirm_bars > 0`（默认 1）时：

1. 突破日 `pidx` 检查通过后加入 `pending_entries`，当日不出信号；
2. 到第 `i` 日（`i - pidx >= confirm_bars`）确认「未跌破确认价 2%」；
3. 旧代码执行 `signals[pidx] = 1` 且 `entry_day[pidx] = closes[pidx]` —— 把买入信号**回填到突破日**。

但「确认成功」这个信息只有第 i 日收盘后才存在。回测引擎按日期读取信号，会在 `pidx` 当天收盘买入，
等于用未来确认结果做过去交易，默认参数（confirm_bars=1）下全部确认型 VPB 买入受污染。

## 修复

确认成功时在当前确认日 `i` 发信号：`signals[i] = 1`、`entry_day[i] = closes[i]`。

## 回归判据（test_signals.py）

`test_confirm_signal_emitted_on_confirmation_day_not_breakout_day`：
40 日横盘 + index 40 放量突破 + index 41 确认不破位，默认 confirm_bars=1：

- `result[40] == 0`（突破日不得提前 BUY）
- `result[41] == 1`（确认日才 BUY）

## 影响范围

`vpb` 策略默认 confirm_bars=1；历史回测与信号按确认日重新计算，不再使用突破日回填。
