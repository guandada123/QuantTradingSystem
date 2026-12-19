-- trades_quarantine / trade_corrections 审计表结构（2026-12-20 归档）
-- 背景：2026-12-15 旧版 GET /api/v1/risk/monitor 读查询副作用造成 REAL_001 本地镜像误平仓，
--       相关记录被移入 trades_quarantine 并写 trade_corrections 修复记录；两表仅作审计，
--       不参与任何 API、ORM 模型或成交/胜率统计，生产库已存在这两张表。
-- 说明：本脚本使用 IF NOT EXISTS，对生产库为幂等空操作；仅用于文档化与空库重建参考。
--       不纳入 alembic 自动迁移链，避免自动 downgrade 误删审计记录。
BEGIN;
SET LOCAL lock_timeout = '2s';
CREATE TABLE IF NOT EXISTS public.trades_quarantine (
    id BIGINT NOT NULL,
    trade_id VARCHAR(50) NOT NULL,
    order_id VARCHAR(50),
    ts_code VARCHAR(10) NOT NULL,
    direction VARCHAR(4) NOT NULL,
    price NUMERIC(10,2) NOT NULL,
    quantity INTEGER NOT NULL,
    amount NUMERIC(20,2) NOT NULL,
    commission NUMERIC(20,2),
    tax NUMERIC(20,2),
    trade_date DATE NOT NULL,
    trade_time TIME WITHOUT TIME ZONE NOT NULL,
    created_at TIMESTAMP WITHOUT TIME ZONE,
    account_id VARCHAR(20),
    profit_loss NUMERIC(20,2),
    correction_id TEXT NOT NULL,
    quarantined_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT now(),
    reason TEXT NOT NULL,
    CONSTRAINT trades_quarantine_pkey PRIMARY KEY (correction_id, id)
);
CREATE TABLE IF NOT EXISTS public.trade_corrections (
    correction_id TEXT NOT NULL,
    account_id VARCHAR(20) NOT NULL,
    reason TEXT NOT NULL,
    trade_ids JSONB NOT NULL,
    pre_state JSONB NOT NULL,
    post_state JSONB NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT now(),
    reversed_at TIMESTAMP WITH TIME ZONE,
    reversal_reason TEXT,
    CONSTRAINT trade_corrections_pkey PRIMARY KEY (correction_id)
);
COMMENT ON TABLE public.trades_quarantine IS
    '本地镜像误平仓隔离记录（仅审计，无 order_id 关联，不计入成交/胜率分母）';
COMMENT ON TABLE public.trade_corrections IS
    '镜像状态修复更正记录（仅审计；券商侧事实未独立核实，未回写券商数据）';
COMMIT;
