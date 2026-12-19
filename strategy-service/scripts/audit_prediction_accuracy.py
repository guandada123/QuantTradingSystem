#!/usr/bin/env python3
"""预测准确度审计脚本（5-2）：涨停事件 T+1/T+3 净均值报告。

用法：
  # 离线 JSON（{ts_code: [{"trade_date": "20261201", "close": 10.0}, ...]}）
  python3 scripts/audit_prediction_accuracy.py --input bars.json --output report.json

  # 只读查询 Postgres daily_quote（需 DATABASE_URL；默认取最近 250 天、按数据量前 50 只）
  python3 scripts/audit_prediction_accuracy.py --from-db --days 250 --max-codes 50 --output report.json

报告包含 `overall_verdict`（可能明确输出「不支持正预测」）、逐周期统计与性质/局限说明。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

_SCRIPT_SERVICE_DIR = Path(__file__).resolve().parent.parent
if str(_SCRIPT_SERVICE_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_SERVICE_DIR))

from services.prediction_audit import (  # noqa: E402
    DEFAULT_HORIZONS,
    DEFAULT_MIN_SAMPLE,
    DEFAULT_ROUND_TRIP_COST_PCT,
    audit_limit_up_events,
)


def _load_from_db(ts_codes: list[str], days: int, max_codes: int) -> dict[str, list[dict]]:
    from datetime import date, timedelta

    from models.database import get_db_session
    from sqlalchemy import bindparam, text

    since = (date.today() - timedelta(days=days)).isoformat()
    bars_by_code: dict[str, list[dict]] = {}
    with get_db_session() as db:
        codes = ts_codes
        if not codes:
            rows = db.execute(
                text(
                    "SELECT ts_code FROM daily_quote WHERE trade_date >= :since "
                    "GROUP BY ts_code HAVING COUNT(*) >= 30 "
                    "ORDER BY COUNT(*) DESC LIMIT :limit"
                ),
                {"since": since, "limit": max_codes},
            ).fetchall()
            codes = [str(r[0]) for r in rows]
        if not codes:
            return bars_by_code
        stmt = text(
            "SELECT ts_code, trade_date, close FROM daily_quote "
            "WHERE trade_date >= :since AND ts_code IN :codes "
            "ORDER BY ts_code, trade_date"
        ).bindparams(bindparam("codes", expanding=True))
        rows = db.execute(stmt, {"since": since, "codes": codes}).fetchall()
    for code, trade_date, close in rows:
        bars_by_code.setdefault(str(code), []).append(
            {"trade_date": str(trade_date), "close": float(close)}
        )
    return bars_by_code


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="涨停事件 T+1/T+3 净均值审计（事后统计）")
    parser.add_argument("--input", default="", help="离线 JSON：{ts_code: [bars]}")
    parser.add_argument("--from-db", action="store_true", help="只读查询 daily_quote")
    parser.add_argument("--ts-codes", default="", help="DB 模式下限定代码（逗号分隔）")
    parser.add_argument("--days", type=int, default=250, help="DB 模式回溯自然日")
    parser.add_argument("--max-codes", type=int, default=50, help="DB 模式自动取代码数上限")
    parser.add_argument("--horizons", default=",".join(str(h) for h in DEFAULT_HORIZONS))
    parser.add_argument("--cost", type=float, default=DEFAULT_ROUND_TRIP_COST_PCT)
    parser.add_argument("--min-sample", type=int, default=DEFAULT_MIN_SAMPLE)
    parser.add_argument("--output", default="", help="输出 JSON 路径（缺省打印 stdout）")
    args = parser.parse_args(argv)

    if args.from_db:
        codes = [c.strip() for c in args.ts_codes.split(",") if c.strip()]
        bars_by_code = _load_from_db(codes, args.days, args.max_codes)
    elif args.input:
        payload = json.loads(Path(args.input).read_text(encoding="utf-8"))
        if isinstance(payload, dict) and "bars_by_code" in payload:
            bars_by_code = payload["bars_by_code"]
        elif isinstance(payload, dict):
            bars_by_code = payload
        else:
            raise SystemExit("输入 JSON 需为 {ts_code: [bars]} 字典")
    else:
        parser.error("需指定 --input 或 --from-db")

    horizons = tuple(int(x) for x in args.horizons.split(",") if x.strip())
    report = audit_limit_up_events(
        bars_by_code,
        horizons=horizons,
        round_trip_cost_pct=args.cost,
        min_sample=args.min_sample,
    )
    text_out = json.dumps(report, ensure_ascii=False, indent=2, default=str)
    if args.output:
        Path(args.output).write_text(text_out + "\n", encoding="utf-8")
    else:
        print(text_out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
