-- 仅为既有订单表补齐条件单字段。发布前由数据库维护人审核，本脚本不回填任何历史记录。
BEGIN;
SET LOCAL lock_timeout = '2s';
ALTER TABLE public.orders ADD COLUMN IF NOT EXISTS trigger_price DECIMAL(10,4);
COMMIT;
