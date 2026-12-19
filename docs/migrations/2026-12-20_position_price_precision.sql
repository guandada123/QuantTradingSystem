-- positions 成本价/现价精度从 numeric(10,2) 扩展到 numeric(10,3)（2026-12-20）
-- 原因：Claw 实盘组合 avg_cost 为三位小数（例如 600584 85.476），588170 ETF 现价 0.802；
--       原两位小数会在 17:10 sync_live_portfolio.py 写入时被四舍五入（85.476→85.48、0.802→0.80）。
-- 影响：仅放宽精度；已有两位小数值保持不变（数值等价 86.42 → 86.420），不改写任何历史数据。
-- 回滚：需先确认无三位小数值后再执行 ALTER ... TYPE numeric(10,2)（本脚本不自动回滚）。
BEGIN;
SET LOCAL lock_timeout = '2s';
ALTER TABLE public.positions
    ALTER COLUMN cost_price TYPE numeric(10,3) USING cost_price::numeric(10,3);
ALTER TABLE public.positions
    ALTER COLUMN current_price TYPE numeric(10,3) USING current_price::numeric(10,3);
COMMIT;
