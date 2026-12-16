"""数据质量监控数据模型：规则定义与库探测状态。"""

from dataclasses import dataclass


@dataclass
class DataQualityRule:
    """数据质量检查规则"""

    name: str
    source: str
    max_freshness_minutes: int = 30  # 最大数据新鲜度（分钟）
    check_weekend: bool = False  # 是否检查周末
    check_gaps: bool = True  # 是否检查数据缺失
    check_anomalies: bool = True  # 是否检查异常值
    # 真实新鲜度来源：查该表该列的最新值。留空则无数据库真值（见 _probe_latest）
    db_table: str | None = None
    db_ts_col: str | None = None
    # True = 盘中数据源。收盘后本就不会更新，非交易时段不应判陈旧
    market_hours_only: bool = False
    # 完整度检查（见 _probe_completeness）：按 db_group_col 分区，最新分区行数
    # 必须 >= min_rows_per_day。两者都留空 = 不做完整度检查。
    # 2026-09-04 加：db_ts_col 通常是 **写入时间戳**（updated_at），灌库只写进
    # 44/5044 只时它照样是"刚刚更新" → 新鲜度对截断完全免疫，必须单独查完整度。
    db_group_col: str | None = None
    min_rows_per_day: int = 0


class _Probe:
    """_probe_latest() 的返回状态（不用 None 表达，避免与「空表」歧义）。"""

    UNMAPPED = "unmapped"  # 该数据源没有配置库表 → 退回进程内记录
    ERROR = "error"  # 查询失败 → 无法判定，按不通过计（fail-safe）
    EMPTY = "empty"  # 表存在但 0 行 → 从未采集过
    OK = "ok"
