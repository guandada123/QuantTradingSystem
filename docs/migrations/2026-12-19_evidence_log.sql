-- evidence_log 表 — 点时证据账本（5-1，2026-12-19）
-- 与 signal_log 共享稳定 signal_id（逻辑引用，不建外键）；记录信号输入证据快照：
-- point_in_time / pit_status / 原文样本 raw_sample / content_hash 可回源核对。
-- 只新建表，不改任何现有表/历史数据。
BEGIN;
SET LOCAL lock_timeout = '2s';
CREATE TABLE IF NOT EXISTS public.evidence_log (
    id SERIAL PRIMARY KEY,
    evidence_id UUID NOT NULL UNIQUE,
    dedupe_key VARCHAR(64) NOT NULL UNIQUE,
    signal_id UUID,
    run_id VARCHAR(64),
    trade_date DATE,
    ts_code VARCHAR(20),
    evidence_type VARCHAR(32) NOT NULL,
    claim VARCHAR(200) NOT NULL,
    source VARCHAR(64) NOT NULL,
    source_ref VARCHAR(255),
    point_in_time TIMESTAMP WITHOUT TIME ZONE,
    pit_status VARCHAR(16) NOT NULL,
    captured_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now(),
    raw_sample TEXT NOT NULL,
    content_hash VARCHAR(64) NOT NULL,
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_evidence_log_signal_id ON public.evidence_log (signal_id);
CREATE INDEX IF NOT EXISTS ix_evidence_log_trade_date ON public.evidence_log (trade_date);
CREATE INDEX IF NOT EXISTS ix_evidence_log_ts_code ON public.evidence_log (ts_code);
CREATE INDEX IF NOT EXISTS ix_evidence_log_type_trade_date
    ON public.evidence_log (evidence_type, trade_date);
COMMENT ON TABLE public.evidence_log IS '点时证据账本（5-1）：point_in_time + 原文样本可回源；pit_status=exact/derived_fallback/missing';
COMMIT;
