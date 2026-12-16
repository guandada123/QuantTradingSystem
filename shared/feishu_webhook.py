"""飞书自定义机器人 Webhook 响应校验（HTTP 200 ≠ 业务成功）。

飞书 Webhook 在参数错误、关键词不匹配、签名失败、频控等场景下仍可能返回
HTTP 200，真正结果在 JSON body 的 ``code``（或旧字段 ``StatusCode``）中：
``0`` 才是成功。只判断 ``status_code == 200`` 会把未被投递的告警/日报当成成功，
导致调用方与定时任务静默漏报。
"""

from __future__ import annotations

from typing import Any


def verify_feishu_webhook_response(resp: Any) -> tuple[bool, str]:
    """校验飞书 Webhook 响应；返回 ``(是否成功, 说明)``。

    fail-closed：非 200、响应非 JSON、结构异常、缺少 code/StatusCode、
    或 code 非 0 均判定为失败，并返回可定位的说明（截断到 200 字符）。
    """
    status = getattr(resp, "status_code", None)
    if status != 200:
        body = getattr(resp, "text", "") or ""
        return False, f"HTTP {status}: {str(body)[:200]}"

    try:
        payload = resp.json()
    except Exception as e:  # noqa: BLE001 —— 200 但响应体不可解析 → 不能当成功
        return False, f"响应不是合法 JSON: {e}"

    if not isinstance(payload, dict):
        return False, f"响应结构异常: {str(payload)[:200]}"

    if "code" in payload:
        code = payload["code"]
    elif "StatusCode" in payload:
        code = payload["StatusCode"]
    else:
        return False, f"响应缺少 code/StatusCode: {str(payload)[:200]}"

    if str(code) != "0":
        msg = payload.get("msg") or payload.get("StatusMessage") or payload.get("message") or ""
        return False, f"飞书业务错误 code={code} msg={msg}"

    return True, "ok"
