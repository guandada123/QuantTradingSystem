"""回测股票池黑名单过滤：剔除 ST/*ST 与科创板(68x)。"""

import logging

logger = logging.getLogger(__name__)


def _exclude_banned(codes: list[str]) -> tuple[list[str], bool]:
    """剔除 ST/*ST 与科创板(68x)，避免回测样本污染与禁买标的混入

    Returns:
        (过滤后代码列表, ST名称过滤是否真的生效)

    2026-09-03 修复: ST 层原实现查 `stock_basic` 表，但该表在库中根本不存在
    （`stock_info` 亦为空且无 name 列）→ 过滤**静默失效**，日志却仍写"已排ST"，
    排查时会先入为主地排除这个方向。改用 `shared.stock_name`
    （astock_code_name.json，5528 条映射，与 execution/ai-scheduler 共用），
    懒加载一次后纯内存查表，无 DB 依赖。

    ⚠️ 创业板 300/301 **不在**排除列表内——USER.md「不碰创业板」与 sim_trade.py
    2026-07-29 已放开创业板的规则冲突未裁决，保持现状不擅自改。
    """
    # 1) 代码层排科创板
    codes = [c for c in codes if not (c.startswith("68") or c.startswith("689"))]
    # 2) 名称层排 ST
    st_filtered = False
    try:
        from shared.stock_name import resolve_name_batch

        names = resolve_name_batch(codes)
        st_set = {c for c in codes if "ST" in str(names.get(c) or "").upper()}
        if st_set:
            logger.info(f"[ReportService] 排除 ST 股票 {len(st_set)} 只: {list(st_set)[:5]}")
            codes = [c for c in codes if c not in st_set]
        st_filtered = True
    except Exception as e:
        # 名称源不可用时如实标注，由调用方在日志里写明"ST未过滤"
        logger.warning(f"[ReportService] ST 过滤失败(跳过名称层): {e}")
    return codes, st_filtered
