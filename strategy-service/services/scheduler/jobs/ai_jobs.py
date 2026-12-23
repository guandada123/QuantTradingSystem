"""定时任务 — AI 每日复盘。"""

import time
from datetime import date
from pathlib import Path

from shared.structured_log import get_logger

logger = get_logger("services.scheduler.jobs")


def _review_share_file() -> Path:
    """共享复盘文件路径：容器内 /app/shared（挂载），本地检出为仓库根 shared/。"""
    service_root = Path(__file__).resolve().parents[3]
    candidates = (service_root / "shared", service_root.parent / "shared")
    for shared_dir in candidates:
        if shared_dir.is_dir():
            return shared_dir / "qts_ai_review.json"
    return candidates[0] / "qts_ai_review.json"


async def ai_review():
    """AI每日复盘：调用AI服务分析当日持仓表现（v1.1 缓存优化版）"""
    t0 = time.monotonic()
    logger.info("[定时任务] 执行AI每日复盘")

    # 持仓数据源接线（2026-10-11 审计 P1-10 修复）：
    # repositories/account_repo.py 是**函数式仓库**（get_positions(db, account_id)），
    # 原先按「对象式」import（`from repositories.account_repo import account_repo`）
    # → 每个交易日 15:30 都 ImportError 静默跳过，功能实际从未执行过。
    try:
        from models.database import get_db_session
        from repositories.account_repo import get_positions as _fetch_positions

        with get_db_session() as db:
            positions = _fetch_positions(db)
    except Exception as e:  # noqa: BLE001 - 数据源不可用须显式降级并留痕
        duration_ms = (time.monotonic() - t0) * 1000
        logger.warning(
            "[定时任务] AI复盘跳过: 持仓数据不可用",
            error=str(e),
            error_type=type(e).__name__,
            duration_ms=round(duration_ms, 1),
        )
        return

    try:
        from core.config import settings

        from services.ai_client import AIClient, ModelProvider

        if not positions:
            duration_ms = (time.monotonic() - t0) * 1000
            logger.info(
                "[定时任务] AI复盘跳过：无持仓数据",
                duration_ms=round(duration_ms, 1),
            )
            return

        # 构建持仓文本（动态→不命中）
        # 字段名以 account_repo.get_positions 的返回为准（profit_loss_ratio）；
        # 原用 pnl_pct（该键不存在）→ 每只股票盈亏恒显示 0.0%（2026-10-11 一并修正）。
        pos_text = "\n".join(
            [
                f"- {p.get('ts_code', '未知')}: 成本{p.get('cost_price', 0):.2f}, "
                f"现价{p.get('current_price', 0):.2f}, "
                f"盈亏{p.get('profit_loss_ratio', 0) * 100:.1f}%"
                for p in positions[:10]
            ]
        )

        # 系统提示词（固定→缓存命中）+ 用户消息（仅变量→不命中）
        system_prompt = """你是一位专业量化分析师。分析要求：
1. 整体收益评估
2. 风险敞口分析
3. 明日操作建议（含止损止盈价位）
4. 市场环境匹配度
输出简洁报告格式。"""

        user_message = f"请分析以下持仓表现：\n{pos_text}"

        # 2026-12-22: 走 OpenCode Go 订阅额度（此前用 DeepSeek 付费 key）
        api_key = settings.OPENCODE_GO_API_KEY
        if not api_key:
            raise ValueError("OPENCODE_GO_API_KEY 未配置")

        client = AIClient(api_keys={ModelProvider.OPENCODE_GO: api_key})
        ai_t0 = time.monotonic()
        response = await client.call(
            provider=ModelProvider.OPENCODE_GO,
            model_name=settings.OPENCODE_GO_MODEL,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_message},
            ],
            temperature=0.3,
            max_tokens=4096,
        )
        ai_duration = (time.monotonic() - ai_t0) * 1000

        if not response.success:
            duration_ms = (time.monotonic() - t0) * 1000
            logger.warning(
                "[定时任务] AI复盘调用失败",
                error=response.error,
                ai_duration_ms=round(ai_duration, 1),
                duration_ms=round(duration_ms, 1),
            )
            return

        # 更新 Grafana 指标
        from main import ai_review_completed_today

        ai_review_completed_today.set(1)

        # ★ v1.2 推送飞书（此前产出只写日志，无人消费）
        try:
            from core.config import settings

            from services.feishu_alert import AlertLevel, AlertType, get_alert_service

            alert = get_alert_service(settings.FEISHU_WEBHOOK)
            if alert and alert.enabled:
                await alert.send_alert(
                    alert_type=AlertType.SIGNAL,
                    level=AlertLevel.INFO,
                    title=f"AI 每日复盘 ({date.today().isoformat()})",
                    content=response.content[:3000],  # 飞书卡片长度限制
                    data={
                        "tokens_in": str(response.input_tokens),
                        "tokens_out": str(response.output_tokens),
                        "cost": str(round(response.cost, 4)) if response.cost else "0",
                    },
                )
            # v2: 同时写入共享文件供 Claw 晚报引用
            try:
                import json as _json

                review_file = _review_share_file()
                review_file.write_text(
                    _json.dumps(
                        {
                            "date": date.today().isoformat(),
                            "content": response.content,
                            "tokens": {"in": response.input_tokens, "out": response.output_tokens},
                            "generated_at": __import__("datetime").datetime.now().isoformat(),
                        },
                        ensure_ascii=False,
                    ),
                    encoding="utf-8",
                )
            except Exception as write_e:  # noqa: BLE001 - 文件同步失败不影响复盘主流程但须留痕
                logger.warning(
                    "[定时任务] AI复盘共享文件写入失败",
                    error=str(write_e),
                    error_type=type(write_e).__name__,
                )
        except Exception as push_e:
            logger.warning(f"[定时任务] AI复盘飞书推送失败(非致命): {push_e}")

        duration_ms = (time.monotonic() - t0) * 1000
        logger.info(
            "[定时任务] AI复盘完成",
            chars=len(response.content),
            tokens_in=response.input_tokens,
            tokens_out=response.output_tokens,
            cost=round(response.cost, 4) if response.cost else 0,
            ai_duration_ms=round(ai_duration, 1),
            duration_ms=round(duration_ms, 1),
        )
    except Exception as e:
        duration_ms = (time.monotonic() - t0) * 1000
        logger.error(
            "[定时任务] AI复盘失败",
            error=str(e),
            duration_ms=round(duration_ms, 1),
        )
