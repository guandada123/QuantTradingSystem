-- signal_outcomes 表 — 信号胜率对账（3-1b，2026-12-19）
-- 对 signal_log 的 BUY/SELL 信号按 daily_quote 结算 T+1/T+3/T+5；
-- 唯一约束 (signal_id, horizon_days) 幂等；只新建表，不改任何现有表/历史数据。
BEGIN;
SET LOCAL lock_timeout = '2s';
CREATE TABLE IF NOT EXISTS public.signal_outcomes (
    id SERIAL PRIMARY KEY,
    outcome_id UUID NOT NULL UNIQUE,
    signal_id UUID NOT NULL,
    horizon_days INTEGER NOT NULL,
    trade_date DATE NOT NULL,
    ts_code VARCHAR(20) NOT NULL,
    strategy_name VARCHAR(50) NOT NULL,
    strategy_version VARCHAR(20) NOT NULL,
    direction VARCHAR(10) NOT NULL,
    confidence NUMERIC(6,4),
    base_date DATE,
    base_close NUMERIC(12,4),
    settle_date DATE,
    settle_close NUMERIC(12,4),
    raw_return NUMERIC(12,6),
    adjusted_return NUMERIC(12,6),
    is_win BOOLEAN,
    status VARCHAR(16) NOT NULL,
    computed_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now(),
    CONSTRAINT uq_signal_outcome_signal_horizon UNIQUE (signal_id, horizon_days)
);
CREATE INDEX IF NOT EXISTS ix_signal_outcomes_signal_id ON public.signal_outcomes (signal_id);
CREATE INDEX IF NOT EXISTS ix_signal_outcomes_trade_date ON public.signal_outcomes (trade_date);
CREATE INDEX IF NOT EXISTS ix_signal_outcomes_horizon_strategy
    ON public.signal_outcomes (horizon_days, strategy_name);
COMMENT ON TABLE public.signal_outcomes IS '信号胜率对账（3-1b）：T+1/T+3/T+5 按 daily_quote 结算，幂等唯一(signal_id,horizon_days)';
COMMIT;
