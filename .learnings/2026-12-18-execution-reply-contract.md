# 执行回执契约：拒单与空响应曾被判成功（2026-12-18）

## 现象

`strategy-service/api/execution.py::_execution_error` 只看顶层 `code==0` 或
`success is True`，但 `execution-service/api/orders.py::submit_order` 对**内层执行失败**
仍然返回 `code=0`，只在 `data.status` 写 `REJECTED`、`data.execution.success=false`。

离线用真实 AST 复现：

- `{"code":0,"data":{"status":"REJECTED","execution":{"success":false}}}` → 被判成功，
  随后 `execute_signal` 发「信号已自动执行」告警并返回 `success=True`
- `{"code":0,"data":{}}` → 同样判成功；现有测试第 41 行还把这种结果断言为成功
- 兼容端点 `POST /v1/orders/submit`（`api/execution.py:237`）只判 `success is False`，
  会把 `code=0` 的 REJECTED 原样透传给 dashboard（`orders.js` 以 `d.code===0` 判成功）

## 修复

1. `execution-service/api/orders.py::submit_order` 响应新增明确的顶层
   `success`（bool，来自 `exec_result.success`）和失败时的 `message`，`code` 保持 0。
2. `strategy-service/api/execution.py::_execution_error` 改为 fail-closed：
   - 顶层 `success is False` → 失败（错误优先取 `error`/`message`，再取内层 `execution.error`）
   - `code==0` 时必须 `data` 非空；`status` 为 `REJECTED/CANCELLED/FAILED/EXPIRED` → 失败
   - `execution.success is False` → 失败
   - 仅 `status == "FILLED"` 且无相反布尔 → 成功
   - 未知/缺失状态 → 失败（`下单响应缺少可确认的成交状态`）
   - legacy `{"success": true}`（无 `code`）仍视为成功，保持旧客户端兼容
3. `/v1/orders/submit` 兼容端点改用同一个 `_execution_error`，失败返回
   `{"code": -1, "success": False, "message": error, "data": ...}`，dashboard 走失败分支。
4. 更新并新增测试：拒绝、缺错误文本的拒绝、空 data、FILLED+execution.success=false、
   未知状态、legacy success=True 等；兼容端点拒绝/空 data 用例各一条。

## 验证

- `pytest -q strategy-service/tests/test_execution_signal_honesty.py strategy-service/tests/test_execution_compat_routes.py strategy-service/tests/test_execution_client.py`
  → 33 passed
- `pytest -q execution-service/tests/test_api_orders.py -k TestSubmitOrder` → 2 passed
- `ruff check` 改动文件 → All checks passed

## 边界

- 未改 `MiniQMTConnector` 与真实下单通道；不改 `AUTO_EXECUTE_SIGNALS` 开关（仍待 Q1 确认）。
- 真实下单通道/前端 dist 是否需重建：兼容端点返回码修正后 dashboard 走 `d.code === 0` 失败分支，前端无需改动。
