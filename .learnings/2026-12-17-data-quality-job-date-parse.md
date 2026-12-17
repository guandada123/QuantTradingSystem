# 数据质量定时任务日期解析失败被静默吞掉（2026-12-17）

## 现象

`services/report_scheduler/data_quality_job.py::_job_data_quality_check`（每天 09:15/15:15 执行）：

1. `SELECT MAX(trade_date) FROM daily_quote` 在 PostgreSQL 对 DATE 列返回 `datetime.date`，
   `str(latest_date)` 为 `'2026-12-16'`。
2. 原代码 `datetime.strptime(str(latest_date), "%Y%m%d")` 必然 `ValueError`。
3. 该异常被内层 `except Exception as metric_e` 以 **debug 级**记录（"非致命"），外层仍打印
   "数据质量检查完成" → 任务实际唯一目的（更新 Prometheus 指标）每次都被静默跳过。
4. 同时用 naive `datetime.now()` 计算新鲜度/落后天数，容器 TZ=UTC 在北京时间 0–8 点差一天。

## 修复

- 新增 `_coerce_trade_date()` 统一处理 date / datetime / `YYYYMMDD` / `YYYY-MM-DD`。
- 新鲜度与 days_behind 改用 `shared.trading_calendar.to_beijing()`（CN_TZ）计算。
- 内层指标更新异常由 debug 提升为 warning，避免再次静默。

## 回归判据（test_data_quality_job.py）

- `_coerce_trade_date` 接受 `date`、`datetime`、`"20261216"`、`"2026-12-16"`，非法值抛 ValueError。
- mock DB `MAX(trade_date)` 返回 `date(2026,12,16)`、null_count=2、当前北京时间 2026-12-17 12:00：
  freshness 更新为 36h（129600s）、gap=2、score=88、online=1、anomaly inc(2)。
