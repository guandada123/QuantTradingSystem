# 数据质量定时任务静默 no-op 与重复指标源（2026-12-17）

## 现象

`services/report_scheduler/data_quality_job.py::_job_data_quality_check`（每天 09:15/15:15 执行）：

1. `SELECT MAX(trade_date) FROM daily_quote` 在 PostgreSQL 对 DATE 列返回 `datetime.date`，
   `str(latest_date)` 为 `'2026-12-16'`。
2. 原代码 `datetime.strptime(str(latest_date), "%Y%m%d")` 必然 `ValueError`。
3. 该异常被内层 `except Exception as metric_e` 以 **debug 级**记录（"非致命"），外层仍打印
   "数据质量检查完成" → 任务唯一目的（更新 Prometheus 指标）每次都被静默跳过。
4. 即使修复解析，该任务自建的简化评分公式（100 - days_behind*10 - null_count）也会覆盖
   完整监控器 `DataQualityMonitor.run_check()`（每 5 分钟后台 run_loop + 交易日历/探活/完整性规则）
   写入的准确指标 —— 属重复实现、口径冲突。

## 修复

- `_job_data_quality_check` 直接委托 `services.data_quality.monitor.run_check()`，
  不再自建 SQL/日期解析/指标写入；仅记录 overall_score 与 passed/total 日志。
- 失败记录 error（保持任务不向调度器抛异常，与既有行为一致）。
- 自建日期解析/指标更新代码随重复实现整体删除（避免双写指标源）。

## 回归判据（test_data_quality_job.py）

- mock `monitor.run_check()` 返回 `{"overall_score": 95, "checks": [...]}` → 确认被 await 一次。
- `monitor.run_check` 抛 RuntimeError → 任务捕获并记录「数据质量检查失败」，不向外抛出。
