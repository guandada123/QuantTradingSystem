-- positions 成本价/现价精度从 numeric(10,2) 扩展到 numeric(10,3)（2026-12-20）
-- 原因：Claw 实盘组合 avg_cost 为三位小数（例如 600584 85.476），588170 ETF 现价 0.802；
--       原两位小数会在 17:10 sync_live_portfolio.py 写入时被四舍五入（85.476→85.48、0.802→0.80）。
-- 影响：仅放宽精度；已有两位小数值保持不变（数值等价 86.42 → 86.420），不改写任何历史数据。
-- 注意：生产库视图 v_positions_summary 直接引用了 cost_price/current_price，
--       必须先 DROP VIEW 再 ALTER COLUMN TYPE，随后按原定义（与 docs/init.sql 一致）重建视图。
-- 回滚：需先确认无三位小数值后再执行 ALTER ... TYPE numeric(10,2)（本脚本不自动回滚）。
BEGIN;
SET LOCAL lock_timeout = '2s';
DROP VIEW IF EXISTS public.v_positions_summary;
ALTER TABLE public.positions
    ALTER COLUMN cost_price TYPE numeric(10,3) USING cost_price::numeric(10,3);
ALTER TABLE public.positions
    ALTER COLUMN current_price TYPE numeric(10,3) USING current_price::numeric(10,3);
CREATE OR REPLACE VIEW public.v_positions_summary AS
SELECT
    p.ts_code,
    s.name AS stock_name,
    p.direction,
    p.total_quantity,
    p.cost_price,
    p.current_price,
    p.market_value,
    p.profit_loss,
    p.profit_loss_ratio,
    p.days_held,
    p.opened_at
FROM public.positions p
JOIN public.stock_pool s ON p.ts_code::text = s.ts_code::text
WHERE p.total_quantity > 0;
COMMENT ON VIEW public.v_positions_summary IS '持仓汇总视图';
COMMIT;
