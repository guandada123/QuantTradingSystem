"""从 Tushare 获取历史日K线数据并写入 PostgreSQL。

用法:
  DATABASE_URL=... TUSHARE_TOKEN=... python3 scripts/fetch_data.py
  python3 scripts/fetch_data.py --start 20250601 --end 20261216

默认区间：截止当日向前 365 天（YYYYMMDD）。
"""

from __future__ import annotations

import argparse
import os
import sys
from datetime import date, timedelta

import pandas as pd
import tushare as ts
from sqlalchemy import create_engine, text

DEFAULT_LOOKBACK_DAYS = 365
STOCKS = [
    ("600519.SH", "贵州茅台"),
    ("000858.SZ", "五粮液"),
    ("600036.SH", "招商银行"),
    ("601318.SH", "中国平安"),
    ("000333.SZ", "美的集团"),
]
COLUMNS = [
    "ts_code",
    "trade_date",
    "open",
    "high",
    "low",
    "close",
    "pre_close",
    "change",
    "pct_change",
    "volume",
    "amount",
]


def default_date_range(today: date | None = None) -> tuple[str, str]:
    """默认区间：截止当日向前 365 天（YYYYMMDD）。"""
    end = today or date.today()
    return (end - timedelta(days=DEFAULT_LOOKBACK_DAYS)).strftime("%Y%m%d"), end.strftime("%Y%m%d")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--start", default=None, help="起始日期 YYYYMMDD（默认截止当日向前 365 天）"
    )
    parser.add_argument("--end", default=None, help="结束日期 YYYYMMDD")
    args = parser.parse_args()

    db_url = os.environ.get("DATABASE_URL")
    if not db_url:
        print("❌ 未配置 DATABASE_URL 环境变量", file=sys.stderr)
        return 1
    token = os.environ.get("TUSHARE_TOKEN")
    if not token:
        print("❌ 未配置 TUSHARE_TOKEN 环境变量", file=sys.stderr)
        return 1

    default_start, default_end = default_date_range()
    start_date = args.start or default_start
    end_date = args.end or default_end

    engine = create_engine(db_url)
    pro = ts.pro_api(token)
    print(f"区间: {start_date} ~ {end_date}")

    total_inserted = 0
    failures = 0
    for ts_code, name in STOCKS:
        print(f"\n=== 获取 {name}({ts_code}) 日K线 ===")
        try:
            df = pro.daily(ts_code=ts_code, start_date=start_date, end_date=end_date)
            if df is None or len(df) == 0:
                print("  ⚠️ 无数据返回")
                failures += 1
                continue

            print(f"  获取到 {len(df)} 条")
            df_db = df.rename(columns={"pct_chg": "pct_change", "vol": "volume"})
            df_db["trade_date"] = pd.to_datetime(df_db["trade_date"]).dt.date
            df_db = df_db[COLUMNS]

            try:
                df_db.to_sql("daily_quote", engine, if_exists="append", index=False, method="multi")
                total_inserted += len(df_db)
                print(f"  ✅ 写入 {len(df_db)} 条")
            except Exception as e:
                if "duplicate" in str(e).lower() or "unique" in str(e).lower():
                    print("  ⚠️ 数据已存在，跳过")
                else:
                    print(f"  ❌ 写入失败: {e}")
                    failures += 1
        except Exception as e:
            print(f"  ❌ 获取失败: {e}")
            failures += 1

    with engine.connect() as conn:
        count = conn.execute(text("SELECT COUNT(*) FROM daily_quote")).scalar()
    print("\n=== 总计 ===")
    print(f"daily_quote 表总行数: {count}")
    print(f"本次写入: {total_inserted} 条，失败标的: {failures}")
    if failures:
        print("\n❌ 数据采集完成但有失败项")
        return 1
    print("\n✅ 数据采集完成")
    return 0


if __name__ == "__main__":
    sys.exit(main())
