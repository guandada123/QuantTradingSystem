-- signal_log 表 — 信号账本（3-1a，2026-12-19）
-- 影子账本：不关联实盘账户、不对 stock_pool 建外键；idempotency_key 唯一保证幂等。
-- 发布前由数据库维护人审核；本脚本只新建表，不改任何现有表/历史数据。
BEGIN;
SET LOCAL lock_timeout = '2s';
CREATE TABLE IF NOT EXISTS public.signal_log (
    id SERIAL PRIMARY KEY,
    signal_id UUID NOT NULL UNIQUE,
    run_id VARCHAR(64) NOT NULL,
    idempotency_key VARCHAR(64) NOT NULL UNIQUE,
    trade_date DATE NOT NULL,
    ts_code VARCHAR(20) NOT NULL,
    name VARCHAR(50),
    strategy_name VARCHAR(50) NOT NULL,
    strategy_version VARCHAR(20) NOT NULL,
    direction VARCHAR(10) NOT NULL,
    confidence NUMERIC(6,4),
    confidence_definition TEXT NOT NULL,
    raw_signal JSON,
    signal_status VARCHAR(16),
    executable BOOLEAN,
    input_asof TIMESTAMP WITHOUT TIME ZONE,
    quote_source VARCHAR(32),
    source VARCHAR(20),
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_signal_log_run_id ON public.signal_log (run_id);
CREATE INDEX IF NOT EXISTS ix_signal_log_trade_date ON public.signal_log (trade_date);
CREATE INDEX IF NOT EXISTS ix_signal_log_ts_code ON public.signal_log (ts_code);
CREATE INDEX IF NOT EXISTS ix_signal_log_trade_date_strategy
    ON public.signal_log (trade_date, strategy_name);
COMMENT ON TABLE public.signal_log IS '信号账本（影子，3-1a）：幂等键唯一，不关联实盘账户';
COMMIT;
