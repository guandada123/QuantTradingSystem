# ADX/DMI 实现口径错误与短数据越界（2026-12-17）

## 现象

`services/indicators/trend.py::calculate_adx`：

1. 数据长度 `n <= period` 时访问 `smooth_tr[period]` 直接抛 `IndexError`（短 K 线数据可打挂调用方）。
2. Wilder 平滑递推写成 `x[i] = x[i-1] - x[i-1]/p + v[i]`，但种子 `x[period]` 是**均值**（sum/p）：
   均值缓存的正确递推应为 `(x[i-1]*(p-1) + v[i]) / p`，原式把 v 当成整期和加入，早期偏大。
3. 首个 ADX 用 `sum(dx[period:2p-1]) / (period-1)`（少取 dx[2p-1] 且除数错），并跳过 dx[2p-1]。
4. `services/market_regime/indicators.py::_calc_adx` 是独立轻量副本，存在同样的均值/和式混用，
   且用滚动 SMA 代替 Wilder 平滑。

## 修复

- `calculate_adx`：短数据（n < 2p）返回等长 NaN 三元组；Wilder 均值递推统一为 `(prev*(p-1)+v)/p`；
  首个 ADX = `mean(dx[p : 2p])`，之后 `adx[i] = (adx[i-1]*(p-1)+dx[i])/p`。
- `market_regime._calc_adx` 复用 `calculate_adx`（NaN→0.0），去掉重复实现。

## 回归判据（test_adx_indicator.py）

- 短数据 n=3/14/27 不崩溃、全 NaN
- 60 根确定性 OHLC 对照独立 Wilder 参考实现：
  last +DI=25.02837633770161、-DI=13.94239321898875、ADX=33.621388047513086、
  adx[27]=33.82985424982943；index 26 为 NaN、27 非 NaN
- 横盘价格 DX/ADX 为 0
- market_regime._calc_adx 短数据返回 0.0、正常数据与 canonical 末值一致

## 影响范围

adx 策略信号、启用市场状态过滤（regime_filter）的回测仓位乘数、market_regime 判定阈值边缘样本。
