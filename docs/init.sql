-- ============================================
-- QuantTradingSystem 数据库初始化脚本
-- 数据库：PostgreSQL 15+
-- 编码：UTF-8
-- 创建时间：2026-06-07
-- ============================================

-- 创建数据库（如果不存在）
-- CREATE DATABASE quant_trading;

-- 连接到数据库
\c quant_trading;

-- 创建扩展
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";
-- 创建扩展（TimescaleDB需要单独安装，Homebrew版本跳过）
-- CREATE EXTENSION IF NOT EXISTS "timescaledb" CASCADE;

-- ============================================
-- 1. 用户与权限表
-- ============================================

-- 用户表
CREATE TABLE IF NOT EXISTS users (
    user_id SERIAL PRIMARY KEY,
    username VARCHAR(50) UNIQUE NOT NULL,
    email VARCHAR(100) UNIQUE NOT NULL,
    password_hash VARCHAR(255) NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

COMMENT ON TABLE users IS '系统用户表';
COMMENT ON COLUMN users.user_id IS '用户ID（主键）';
COMMENT ON COLUMN users.username IS '用户名';
COMMENT ON COLUMN users.email IS '邮箱地址';

-- ============================================
-- 2. 股票基础数据表
-- ============================================

-- 股票池表
CREATE TABLE IF NOT EXISTS stock_pool (
    id SERIAL PRIMARY KEY,
    ts_code VARCHAR(10) UNIQUE NOT NULL,
    name VARCHAR(50) NOT NULL,
    industry VARCHAR(50),
    sector VARCHAR(50),
    list_date DATE,
    market VARCHAR(10),  -- 主板/中小板/创业板/科创板
    is_active BOOLEAN DEFAULT TRUE,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX idx_stock_pool_ts_code ON stock_pool(ts_code);
CREATE INDEX idx_stock_pool_industry ON stock_pool(industry);
COMMENT ON TABLE stock_pool IS '股票池表，存储可交易的股票列表';

-- 股票基本信息表
CREATE TABLE IF NOT EXISTS stock_info (
    id SERIAL PRIMARY KEY,
    ts_code VARCHAR(10) UNIQUE NOT NULL REFERENCES stock_pool(ts_code),
    total_share BIGINT,  -- 总股本
    float_share BIGINT,    -- 流通股本
    total_assets DECIMAL(20,2),  -- 总资产
    total_liabilities DECIMAL(20,2),  -- 总负债
    total_market_cap DECIMAL(20,2),  -- 总市值
    float_market_cap DECIMAL(20,2),  -- 流通市值
    pe_ratio DECIMAL(10,2),  -- 市盈率
    pb_ratio DECIMAL(10,2),  -- 市净率
    roe DECIMAL(10,4),  -- 净资产收益率
    debt_ratio DECIMAL(10,4),  -- 资产负债率
    revenue_growth DECIMAL(10,4),  -- 营收增长率
    profit_growth DECIMAL(10,4),  -- 利润增长率
    updated_date DATE,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

COMMENT ON TABLE stock_info IS '股票基本面信息表';

-- ============================================
-- 3. 行情数据表（使用TimescaleDB分区）
-- ============================================

-- 日行情数据表
CREATE TABLE IF NOT EXISTS daily_quote (
    id BIGSERIAL PRIMARY KEY,
    ts_code VARCHAR(10) NOT NULL REFERENCES stock_pool(ts_code),
    trade_date DATE NOT NULL,
    open DECIMAL(10,2),
    high DECIMAL(10,2),
    low DECIMAL(10,2),
    close DECIMAL(10,2),
    pre_close DECIMAL(10,2),
    change DECIMAL(10,2),
    pct_change DECIMAL(10,2),
    volume BIGINT,
    amount DECIMAL(20,2),
    turnover_ratio DECIMAL(10,4),  -- 换手率
    pe_ratio DECIMAL(10,2),
    pb_ratio DECIMAL(10,2),
    ps_ratio DECIMAL(10,2),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(ts_code, trade_date)
);

-- 创建普通索引替代TimescaleDB超表（本地开发环境）
CREATE INDEX idx_daily_quote_date ON daily_quote(trade_date DESC);

CREATE INDEX idx_daily_quote_ts_code_date ON daily_quote(ts_code, trade_date DESC);
COMMENT ON TABLE daily_quote IS '日行情数据表';

-- 分钟级K线数据表（存储在QuestDB，这里仅作为元数据）
CREATE TABLE IF NOT EXISTS minute_quote_metadata (
    id BIGSERIAL PRIMARY KEY,
    ts_code VARCHAR(10) NOT NULL REFERENCES stock_pool(ts_code),
    freq VARCHAR(5) NOT NULL,  -- 1min/5min/15min/30min/60min
    questdb_table_name VARCHAR(50),  -- QuestDB中的表名
    start_date DATE,
    end_date DATE,
    record_count INTEGER,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(ts_code, freq)
);

COMMENT ON TABLE minute_quote_metadata IS '分钟级K线元数据表，实际数据存储在QuestDB';

-- ============================================
-- 4. 技术指标表
-- ============================================

-- 技术指标数据表
CREATE TABLE IF NOT EXISTS technical_indicators (
    id BIGSERIAL PRIMARY KEY,
    ts_code VARCHAR(10) NOT NULL REFERENCES stock_pool(ts_code),
    trade_date DATE NOT NULL,
    indicator_name VARCHAR(20) NOT NULL,  -- MA/MACD/RSI/KDJ/BOLL/ATR等
    indicator_value DECIMAL(20,6),  -- 指标值（如MA5/MA10）
    indicator_signal INTEGER,  -- 信号：1买入/0持有/-1卖出
    params JSONB,  -- 指标参数（如{"n": 5}）
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(ts_code, trade_date, indicator_name)
);

CREATE INDEX idx_technical_indicators_ts_code_date ON technical_indicators(ts_code, trade_date DESC);
COMMENT ON TABLE technical_indicators IS '技术指标数据表';

-- ============================================
-- 5. 交易信号表
-- ============================================

-- 交易信号表
CREATE TABLE IF NOT EXISTS trading_signal (
    id BIGSERIAL PRIMARY KEY,
    signal_id UUID UNIQUE DEFAULT uuid_generate_v4(),
    ts_code VARCHAR(10) NOT NULL REFERENCES stock_pool(ts_code),
    signal_type VARCHAR(10) NOT NULL,  -- 'BUY'/'SELL'/'HOLD'
    signal_strength DECIMAL(5,2),  -- 信号强度（0-100）
    strategy_name VARCHAR(50) NOT NULL,  -- 策略名称
    strategy_version VARCHAR(20),  -- 策略版本
    indicator_signals JSONB,  -- 各指标信号详情
    confidence_score DECIMAL(5,2),  -- 置信度评分
    target_price DECIMAL(10,2),  -- 目标价位
    stop_loss_price DECIMAL(10,2),  -- 止损价位
    take_profit_price DECIMAL(10,2),  -- 止盈价位
    timeframe VARCHAR(10),  -- 时间框架：1d/1w/1M
    generated_at TIMESTAMP NOT NULL,
    executed BOOLEAN DEFAULT FALSE,
    executed_at TIMESTAMP,
    execution_result JSONB,  -- 执行结果
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX idx_trading_signal_ts_code ON trading_signal(ts_code);
CREATE INDEX idx_trading_signal_generated_at ON trading_signal(generated_at DESC);
CREATE INDEX idx_trading_signal_executed ON trading_signal(executed);
COMMENT ON TABLE trading_signal IS '交易信号表，存储策略生成的买卖信号';

-- ============================================
-- 6. 订单与交易表
-- ============================================

-- 订单表
CREATE TABLE IF NOT EXISTS orders (
    id BIGSERIAL PRIMARY KEY,
    order_id VARCHAR(50) UNIQUE NOT NULL,
    ts_code VARCHAR(10) NOT NULL REFERENCES stock_pool(ts_code),
    direction VARCHAR(4) NOT NULL,  -- 'BUY'/'SELL'
    order_type VARCHAR(10) NOT NULL,  -- 'LIMIT'/'MARKET'/'STOP'/'STOP_LIMIT'
    price DECIMAL(10,2),  -- 委托价格（市价单可为空）
    quantity INTEGER NOT NULL,  -- 委托数量
    amount DECIMAL(20,2),  -- 委托金额
    trigger_price DECIMAL(10,4),  -- 条件单触发价，非条件单可为空
    status VARCHAR(20) NOT NULL,  -- 'PENDING'/'PARTIAL'/'FILLED'/'CANCELED'/'REJECTED'
    filled_price DECIMAL(10,2),  -- 成交价格
    filled_quantity INTEGER,  -- 成交数量
    filled_amount DECIMAL(20,2),  -- 成交金额
    commission DECIMAL(20,2),  -- 佣金
    tax DECIMAL(20,2),  -- 印花税
    slippage DECIMAL(10,2),  -- 滑点
    order_source VARCHAR(20),  -- 'MANUAL'/'AUTO'/'AI'
    strategy_name VARCHAR(50),  -- 关联策略
    signal_id UUID REFERENCES trading_signal(signal_id),
    error_message TEXT,  -- 错误信息
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX idx_orders_ts_code ON orders(ts_code);
CREATE INDEX idx_orders_status ON orders(status);
CREATE INDEX idx_orders_created_at ON orders(created_at DESC);
COMMENT ON TABLE orders IS '订单表，存储所有交易订单';

-- 成交记录表
CREATE TABLE IF NOT EXISTS trades (
    id BIGSERIAL PRIMARY KEY,
    trade_id VARCHAR(50) UNIQUE NOT NULL,
    order_id VARCHAR(50) REFERENCES orders(order_id),
    ts_code VARCHAR(10) NOT NULL REFERENCES stock_pool(ts_code),
    direction VARCHAR(4) NOT NULL,  -- 'BUY'/'SELL'
    price DECIMAL(10,2) NOT NULL,  -- 成交价格
    quantity INTEGER NOT NULL,  -- 成交数量
    amount DECIMAL(20,2) NOT NULL,  -- 成交金额
    commission DECIMAL(20,2),  -- 佣金
    tax DECIMAL(20,2),  -- 印花税
    trade_date DATE NOT NULL,
    trade_time TIME NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX idx_trades_ts_code ON trades(ts_code);
CREATE INDEX idx_trades_trade_date ON trades(trade_date DESC);
COMMENT ON TABLE trades IS '成交记录表，存储每笔成交明细';

-- ============================================
-- 7. 持仓与账户表
-- ============================================

-- 持仓表
-- 2026-10-12 补：`account_id` 曾**只存在于代码、未进 schema** ——
-- execution-service 的 positions 查询按多账户写（WHERE account_id = :aid），
-- 但表里没有该列 → `GET /api/v1/positions` 长期 **500**（UndefinedColumn），
-- 被鉴权 401/测试跳过掩盖。线上库已用 ALTER 补列（见 commit），此处同步进 init。
-- ✅ 2026-10-12 已修：唯一键由 `ts_code` 单列改为 `(account_id, ts_code)`，
--    与代码的多账户查询 `WHERE account_id = :aid AND ts_code = :tc` 一致。
CREATE TABLE IF NOT EXISTS positions (
    id BIGSERIAL PRIMARY KEY,
    account_id VARCHAR(20) NOT NULL DEFAULT 'REAL_001',  -- 多账户改造（与 accounts.account_id 对齐）
    ts_code VARCHAR(10) NOT NULL REFERENCES stock_pool(ts_code),
    direction VARCHAR(4) NOT NULL,  -- 'LONG'/'SHORT'
    total_quantity INTEGER NOT NULL,  -- 总持仓数量
    available_quantity INTEGER NOT NULL,  -- 可用数量（可卖出）
    locked_quantity INTEGER DEFAULT 0,  -- 锁定数量（挂单中）
    cost_price DECIMAL(10,3) NOT NULL,  -- 持仓成本价（三位小数：对齐 Claw 实盘 avg_cost，如 85.476）
    current_price DECIMAL(10,3),  -- 当前价格（三位小数：ETF 如 0.802）
    market_value DECIMAL(20,2),  -- 市值
    profit_loss DECIMAL(20,2),  -- 浮动盈亏
    profit_loss_ratio DECIMAL(10,4),  -- 盈亏比例
    days_held INTEGER,  -- 持仓天数
    stop_loss_price DECIMAL(10,2),  -- 止损价
    take_profit_price DECIMAL(10,2),  -- 止盈价
    strategy_name VARCHAR(50),  -- 建仓策略
    opened_at TIMESTAMP NOT NULL,  -- 开仓时间
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    ,CONSTRAINT positions_account_ts_code_key UNIQUE (account_id, ts_code)  -- 多账户：同标的可按账户各持一份
);

CREATE INDEX idx_positions_ts_code ON positions(ts_code);
COMMENT ON TABLE positions IS '持仓表，存储当前持仓详情';

-- 账户表
CREATE TABLE IF NOT EXISTS accounts (
    id BIGSERIAL PRIMARY KEY,
    account_id VARCHAR(50) UNIQUE NOT NULL,
    account_name VARCHAR(50),
    account_type VARCHAR(20) NOT NULL,  -- 'SIMULATION'/'REAL'
    total_assets DECIMAL(20,2),  -- 总资产
    available_cash DECIMAL(20,2),  -- 可用资金
    market_value DECIMAL(20,2),  -- 持仓市值
    total_profit_loss DECIMAL(20,2),  -- 总盈亏
    total_profit_loss_ratio DECIMAL(10,4),  -- 总盈亏比例
    day_profit_loss DECIMAL(20,2),  -- 当日盈亏
    day_profit_loss_ratio DECIMAL(10,4),  -- 当日盈亏比例
    max_drawdown DECIMAL(10,4),  -- 最大回撤
    sharpe_ratio DECIMAL(10,4),  -- 夏普比率
    win_rate DECIMAL(10,4),  -- 胜率
    profit_loss_ratio DECIMAL(10,4),  -- 盈亏比
    total_trades INTEGER,  -- 总交易次数
    winning_trades INTEGER,  -- 盈利交易次数
    losing_trades INTEGER,  -- 亏损交易次数
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

COMMENT ON TABLE accounts IS '账户表，存储账户资金与绩效信息';

-- ============================================
-- 8. 策略与回测表
-- ============================================

-- 策略表
CREATE TABLE IF NOT EXISTS strategies (
    id SERIAL PRIMARY KEY,
    strategy_name VARCHAR(50) UNIQUE NOT NULL,
    strategy_version VARCHAR(20) NOT NULL,
    strategy_type VARCHAR(20),  -- 'TECHNICAL'/'ML'/'RL'/'HYBRID'
    description TEXT,
    parameters JSONB,  -- 策略参数
    indicators JSONB,  -- 使用的技术指标
    risk_control JSONB,  -- 风控规则
    is_active BOOLEAN DEFAULT TRUE,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(strategy_name, strategy_version)
);

COMMENT ON TABLE strategies IS '策略表，存储所有交易策略';

-- 回测结果表
CREATE TABLE IF NOT EXISTS backtest_results (
    id BIGSERIAL PRIMARY KEY,
    backtest_id UUID DEFAULT uuid_generate_v4(),
    strategy_name VARCHAR(50) NOT NULL,
    strategy_version VARCHAR(20) NOT NULL,
    ts_code VARCHAR(20) NOT NULL DEFAULT '',  -- 回测标的代码
    start_date DATE NOT NULL,
    end_date DATE NOT NULL,
    initial_cash DECIMAL(20,2) NOT NULL,
    final_value DECIMAL(20,2) NOT NULL,
    total_return DECIMAL(10,4),  -- 总收益率
    annual_return DECIMAL(10,4),  -- 年化收益率
    sharpe_ratio DECIMAL(10,4),  -- 夏普比率
    max_drawdown DECIMAL(10,4),  -- 最大回撤
    win_rate DECIMAL(10,4),  -- 胜率
    profit_loss_ratio DECIMAL(10,4),  -- 盈亏比
    total_trades INTEGER,  -- 总交易次数
    winning_trades INTEGER,  -- 盈利次数
    losing_trades INTEGER,  -- 亏损次数
    avg_holding_days DECIMAL(10,2),  -- 平均持仓天数
    backtest_details JSONB,  -- 回测详情（每日净值、交易记录等）
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX idx_backtest_results_strategy ON backtest_results(strategy_name);
CREATE INDEX idx_backtest_results_ts_code ON backtest_results(ts_code);
COMMENT ON TABLE backtest_results IS '回测结果表';

-- ============================================
-- 9. 回测报告表
-- ============================================
CREATE TABLE IF NOT EXISTS backtest_reports (
    id BIGSERIAL PRIMARY KEY,
    report_id UUID DEFAULT uuid_generate_v4(),
    report_type VARCHAR(10) NOT NULL,       -- daily / weekly / monthly
    report_date DATE NOT NULL,              -- 报告日期
    ts_codes TEXT[],                        -- 回测标的列表
    strategy_count INTEGER DEFAULT 0,       -- 覆盖策略数
    strategies_covered JSONB,               -- 覆盖策略详情
    summary JSONB,                          -- 摘要（指标汇总）
    detail_content TEXT,                    -- 报告正文（Markdown）
    feishu_msg_id VARCHAR(100),             -- 飞书消息ID
    push_success BOOLEAN DEFAULT FALSE,     -- 推送成功标记
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX idx_reports_type_date ON backtest_reports(report_type, report_date);
COMMENT ON TABLE backtest_reports IS '回测报告表';

-- ============================================
-- 10. AI调用日志表
-- ============================================

-- AI模型调用日志表
CREATE TABLE IF NOT EXISTS ai_call_log (
    id BIGSERIAL PRIMARY KEY,
    call_id UUID DEFAULT uuid_generate_v4(),
    task_type VARCHAR(50) NOT NULL,  -- 任务类型
    model_name VARCHAR(50) NOT NULL,  -- 模型名称
    model_version VARCHAR(20),  -- 模型版本
    input_tokens INTEGER,  -- 输入Token数
    output_tokens INTEGER,  -- 输出Token数
    total_tokens INTEGER,  -- 总Token数
    cost DECIMAL(10,4),  -- 成本（美元）
    latency_ms INTEGER,  -- 延迟（毫秒）
    status VARCHAR(20),  -- 'SUCCESS'/'FAILED'/'TIMEOUT'
    error_message TEXT,  -- 错误信息
    request_payload JSONB,  -- 请求数据
    response_payload JSONB,  -- 响应数据
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX idx_ai_call_log_model ON ai_call_log(model_name);
CREATE INDEX idx_ai_call_log_created_at ON ai_call_log(created_at DESC);
COMMENT ON TABLE ai_call_log IS 'AI模型调用日志表，用于成本分析和优化';

-- AI模型成本统计表（物化视图）
CREATE MATERIALIZED VIEW IF NOT EXISTS ai_cost_daily_stats AS
SELECT
    DATE(created_at) as date,
    model_name,
    task_type,
    COUNT(*) as call_count,
    SUM(input_tokens) as total_input_tokens,
    SUM(output_tokens) as total_output_tokens,
    SUM(total_tokens) as total_tokens,
    SUM(cost) as total_cost,
    AVG(latency_ms) as avg_latency_ms,
    COUNT(CASE WHEN status = 'SUCCESS' THEN 1 END) as success_count,
    COUNT(CASE WHEN status = 'FAILED' THEN 1 END) as failed_count
FROM ai_call_log
GROUP BY DATE(created_at), model_name, task_type
WITH NO DATA;

COMMENT ON MATERIALIZED VIEW ai_cost_daily_stats IS 'AI模型成本日统计物化视图';

-- ============================================
-- 10. 风险管理表
-- ============================================

-- 风险事件表
CREATE TABLE IF NOT EXISTS risk_events (
    id BIGSERIAL PRIMARY KEY,
    event_id UUID DEFAULT uuid_generate_v4(),
    event_type VARCHAR(50) NOT NULL,  -- 'DRAWDOWN'/'LOSS'/'CONCENTRATION'/'VOLATILITY'
    severity VARCHAR(10) NOT NULL,  -- 'LOW'/'MEDIUM'/'HIGH'/'CRITICAL'
    ts_code VARCHAR(10) REFERENCES stock_pool(ts_code),
    account_id VARCHAR(50) REFERENCES accounts(account_id),
    description TEXT,
    threshold_value DECIMAL(20,4),  -- 阈值
    actual_value DECIMAL(20,4),  -- 实际值
    action_taken VARCHAR(50),  -- 'WARN'/'REDUCE'/'LIQUIDATE'/'STOP'
    is_resolved BOOLEAN DEFAULT FALSE,
    resolved_at TIMESTAMP,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX idx_risk_events_created_at ON risk_events(created_at DESC);
COMMENT ON TABLE risk_events IS '风险事件表，记录所有风险预警与处理';

-- ============================================
-- 11. 系统配置表
-- ============================================

-- 系统配置表
CREATE TABLE IF NOT EXISTS system_config (
    id SERIAL PRIMARY KEY,
    config_key VARCHAR(50) UNIQUE NOT NULL,
    config_value TEXT,
    config_type VARCHAR(20),  -- 'STRING'/'INTEGER'/'FLOAT'/'BOOLEAN'/'JSON'
    description TEXT,
    is_active BOOLEAN DEFAULT TRUE,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

COMMENT ON TABLE system_config IS '系统配置表';

-- 插入默认配置
INSERT INTO system_config (config_key, config_value, config_type, description) VALUES
('max_position_ratio', '0.30', 'FLOAT', '单只股票最大仓位比例'),
('max_total_positions', '3', 'INTEGER', '最大持仓数量'),
('stop_loss_ratio', '0.08', 'FLOAT', '止损比例'),
('take_profit_ratio', '0.30', 'FLOAT', '止盈比例'),
('max_daily_loss', '0.05', 'FLOAT', '单日最大亏损比例'),
('ai_budget_total', '10000', 'INTEGER', 'AI调用总预算（美元）'),
('data_source_priority', '["tdx", "tushare", "akshare"]', 'JSON', '数据源优先级（tdx/通达信 > tushare > akshare）'),
('data_source', 'tushare', 'STRING', '当前活跃数据源（tdx / tushare / akshare）')
ON CONFLICT (config_key) DO NOTHING;

-- ============================================
-- 12. 创建索引与约束
-- ============================================

-- 创建复合索引
CREATE INDEX idx_daily_quote_date_close ON daily_quote(trade_date DESC, close);

-- 创建分区表（如果不使用TimescaleDB，使用PostgreSQL原生分区）
-- 已经在上面使用TimescaleDB的create_hypertable实现分区

-- ============================================
-- 13. 创建视图
-- ============================================

-- 持仓汇总视图
CREATE OR REPLACE VIEW v_positions_summary AS
SELECT
    p.ts_code,
    s.name as stock_name,
    p.direction,
    p.total_quantity,
    p.cost_price,
    p.current_price,
    p.market_value,
    p.profit_loss,
    p.profit_loss_ratio,
    p.days_held,
    p.opened_at
FROM positions p
JOIN stock_pool s ON p.ts_code = s.ts_code
WHERE p.total_quantity > 0;

COMMENT ON VIEW v_positions_summary IS '持仓汇总视图';

-- 账户绩效视图
CREATE OR REPLACE VIEW v_account_performance AS
SELECT
    a.account_id,
    a.account_name,
    a.account_type,
    a.total_assets,
    a.available_cash,
    a.market_value,
    a.total_profit_loss,
    a.total_profit_loss_ratio,
    a.day_profit_loss,
    a.max_drawdown,
    a.sharpe_ratio,
    a.win_rate,
    a.total_trades,
    a.updated_at
FROM accounts a;

COMMENT ON VIEW v_account_performance IS '账户绩效视图';

-- ============================================
-- 14. 创建存储过程与函数
-- ============================================

-- 更新持仓盈亏的存储过程
CREATE OR REPLACE FUNCTION update_positions_profit_loss()
RETURNS VOID AS $$
BEGIN
    UPDATE positions p
    SET
        current_price = (
            SELECT close
            FROM daily_quote d
            WHERE d.ts_code = p.ts_code
            ORDER BY trade_date DESC
            LIMIT 1
        ),
        market_value = total_quantity * (
            SELECT close
            FROM daily_quote d
            WHERE d.ts_code = p.ts_code
            ORDER BY trade_date DESC
            LIMIT 1
        ),
        profit_loss = (
            SELECT close
            FROM daily_quote d
            WHERE d.ts_code = p.ts_code
            ORDER BY trade_date DESC
            LIMIT 1
        ) * total_quantity - cost_price * total_quantity,
        profit_loss_ratio = (
            (
                SELECT close
                FROM daily_quote d
                WHERE d.ts_code = p.ts_code
                ORDER BY trade_date DESC
                LIMIT 1
            ) - cost_price
        ) / cost_price,
        updated_at = CURRENT_TIMESTAMP
    WHERE total_quantity > 0;
END;
$$ LANGUAGE plpgsql;

COMMENT ON FUNCTION update_positions_profit_loss() IS '更新所有持仓的盈亏信息';

-- ============================================
-- 15. 初始化数据
-- ============================================

-- 插入示例股票池数据（A股主板+中小板）
INSERT INTO stock_pool (ts_code, name, industry, sector, list_date, market) VALUES
('600519.SH', '贵州茅台', '食品饮料', '消费', '2001-08-27', '主板'),
('000858.SZ', '五粮液', '食品饮料', '消费', '1998-04-27', '主板'),
('600036.SH', '招商银行', '银行', '金融', '2002-04-09', '主板'),
('601318.SH', '中国平安', '保险', '金融', '2007-03-01', '主板'),
('000333.SZ', '美的集团', '家电', '消费', '2013-09-18', '主板'),
('002415.SZ', '海康威视', '电子', '科技', '2010-05-28', '中小板'),
('600276.SH', '恒瑞医药', '医药', '医药', '2000-10-18', '主板'),
('000568.SZ', '泸州老窖', '食品饮料', '消费', '1994-05-09', '主板'),
('601888.SH', '中国中免', '商贸零售', '消费', '2009-10-15', '主板'),
('002475.SZ', '立讯精密', '电子', '科技', '2010-09-15', '中小板')
ON CONFLICT (ts_code) DO NOTHING;

-- 插入示例账户数据
INSERT INTO accounts (account_id, account_name, account_type, total_assets, available_cash, market_value)
VALUES
('SIM_001', '模拟账户', 'SIMULATION', 50000.00, 50000.00, 0.00),
('REAL_001', '实盘账户', 'REAL', 30000.00, 30000.00, 0.00)
ON CONFLICT (account_id) DO NOTHING;

-- ============================================
-- 补齐运行时依赖但模型层未定义的表/列
-- （代码直接裸 SQL 写入，缺失会导致 job 静默失败；
--   由统一巡检中枢 2026-08-31 发现并补齐）
-- ============================================

CREATE TABLE IF NOT EXISTS index_snapshots (
    id           BIGSERIAL PRIMARY KEY,
    ts_code      VARCHAR(20)  NOT NULL,
    price        NUMERIC(12,4),
    pct_change   NUMERIC(10,4),
    volume       BIGINT,
    recorded_at  TIMESTAMP    NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_index_snapshots_ts   ON index_snapshots(ts_code);
CREATE INDEX IF NOT EXISTS idx_index_snapshots_time ON index_snapshots(recorded_at DESC);

CREATE TABLE IF NOT EXISTS daily_snapshots (
    date       DATE     PRIMARY KEY,
    data       JSONB    NOT NULL,
    updated_at TIMESTAMP NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS alert_rules (
    id             SERIAL PRIMARY KEY,
    name           VARCHAR(100) NOT NULL,
    condition_expr TEXT         NOT NULL,
    threshold      NUMERIC(16,6),
    level          VARCHAR(20)  NOT NULL DEFAULT 'info',
    enabled        BOOLEAN      NOT NULL DEFAULT TRUE,
    created_at     TIMESTAMP    NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS alerts (
    id           BIGSERIAL PRIMARY KEY,
    rule_id      INTEGER REFERENCES alert_rules(id),
    level        VARCHAR(20) NOT NULL,
    message      TEXT,
    triggered_at TIMESTAMP   NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_alerts_time ON alerts(triggered_at DESC);

-- ─── 告警引擎补齐（2026-09-29）────────────────────────────────────────
-- 背景：这两张表自建库起就是**空转** —— `alert_rules` 0 行（API 只能读硬编码默认值）、
--   `alerts` 无任何写入方，而且**表结构与 API 读取的列不一致**：
--   `strategy-service/api/alerts.py` 读 `id, ts_code, alert_type, level, message, triggered_at, status`，
--   表里只有 `id, rule_id, level, message, triggered_at` → SELECT 报列不存在，
--   被 `except Exception` 吞掉后**永远返回「暂无告警记录」**（看着像"没有告警"，其实是从没查通）。
-- 处置：① 补齐 3 列；② 把 API 里硬编码的 4 条默认规则**落库为真值源**；
--   ③ 生产者 `scripts/generate_alerts.py` 按规则评估并写 alerts（无输入的规则如实报"跳过"）。
ALTER TABLE alerts ADD COLUMN IF NOT EXISTS ts_code    VARCHAR(16);
ALTER TABLE alerts ADD COLUMN IF NOT EXISTS alert_type VARCHAR(40);
ALTER TABLE alerts ADD COLUMN IF NOT EXISTS status     VARCHAR(16) NOT NULL DEFAULT 'open';
CREATE INDEX IF NOT EXISTS idx_alerts_rule_time ON alerts(rule_id, triggered_at DESC);
CREATE INDEX IF NOT EXISTS idx_alerts_status    ON alerts(status, triggered_at DESC);

-- ─── 告警生命周期补齐（2026-11-19，T-020）──────────────────────────────
-- 背景：`alerts.status` 只增不减 —— 脚本只 `INSERT ... status='open'`，
--   条件消失后历史 open 行永远挂在面板上（同一 rule_id 已累积 4 行等价告警），
--   `GET /api/v1/alerts?status=open` 的条数因此随天数线性失真。
-- 处置：加 1 个可空列 + 1 个部分索引；关闭动作只 `UPDATE status='resolved'`（不删行，可回溯）。
ALTER TABLE alerts ADD COLUMN IF NOT EXISTS resolved_at TIMESTAMP;
CREATE INDEX IF NOT EXISTS idx_alerts_open_rule ON alerts(rule_id) WHERE status = 'open';

-- 规则播种（幂等：按 name 去重）。口径与 API 默认值一致，不额外发明业务规则。
INSERT INTO alert_rules (name, condition_expr, threshold, level, enabled)
SELECT v.name, v.condition_expr, v.threshold, v.level, TRUE
FROM (VALUES
    ('单日亏损超5%',      'day_pnl_ratio < -0.05',  -0.05::numeric, 'critical'),
    ('最大回撤超15%',     'drawdown > 0.15',          0.15::numeric, 'warning'),
    ('持仓集中度超50%',   'concentration > 0.5',      0.50::numeric, 'warning'),
    ('连续亏损3次',       'consecutive_loss >= 3',       3::numeric, 'info')
) AS v(name, condition_expr, threshold, level)
WHERE NOT EXISTS (SELECT 1 FROM alert_rules r WHERE r.name = v.name);

-- 技术指标列：由指标计算/回填任务写入，未回填前为 NULL（前端展示 N/A）
ALTER TABLE daily_quote ADD COLUMN IF NOT EXISTS ma20  NUMERIC(12,4);
ALTER TABLE daily_quote ADD COLUMN IF NOT EXISTS rsi14 NUMERIC(10,4);

-- ============================================
-- 完成
-- ============================================

-- 显示所有表
\dt

-- 显示所有视图
\dv

-- 完成提示
SELECT 'Database initialization completed successfully!' as status;

-- ═══════════════════════════════════════════════════════════════════
-- 时区统一为北京时间（2026-09-29）
-- 背景：库与容器都是 UTC 时，`CURRENT_TIMESTAMP`/`now()` 落到
--   `timestamp without time zone` 列上会写成 UTC 墙钟 → 早 8 小时，
--   凌晨写入的行日期会被记成前一天（实测 daily_quote.updated_at = created_at - 8h）。
-- 注意：容器环境变量 TZ **不改变 PG 的 timezone GUC**（它来自 postgresql.conf 的
--   `timezone='UTC'`），必须在库级别设置；新建库时会执行到这里。
-- ═══════════════════════════════════════════════════════════════════
ALTER DATABASE quant_trading SET timezone TO 'Asia/Shanghai';

-- ════════════════════════════════════════════════════════════════════
-- 2026-10-12 结构对齐（由「契约测试真跑」发现 + 「模型 vs 库」全量对账确认）
-- 背景：多账户改造与若干特性**代码先行、schema 没到**，导致
--   `GET /api/v1/positions` 与 `/api/v1/orders/summary/daily` 长期 500，被 401/测试跳过掩盖。
-- 迁移脚本（已对现有库执行）：docs/migrations/2026-10-12_align_code_and_schema.sql
-- ════════════════════════════════════════════════════════════════════
ALTER TABLE accounts        ADD COLUMN IF NOT EXISTS currency VARCHAR(10) DEFAULT 'CNY';
ALTER TABLE orders          ADD COLUMN IF NOT EXISTS account_id VARCHAR(20) DEFAULT 'REAL_001' NOT NULL;
ALTER TABLE trades          ADD COLUMN IF NOT EXISTS account_id VARCHAR(20);
ALTER TABLE trades          ADD COLUMN IF NOT EXISTS profit_loss NUMERIC(20,2);
ALTER TABLE stock_info      ADD COLUMN IF NOT EXISTS pe NUMERIC(10,2);
ALTER TABLE stock_info      ADD COLUMN IF NOT EXISTS pb NUMERIC(10,2);
ALTER TABLE stock_info      ADD COLUMN IF NOT EXISTS total_mv NUMERIC(20,2);
ALTER TABLE stock_info      ADD COLUMN IF NOT EXISTS circ_mv NUMERIC(20,2);
ALTER TABLE stock_info      ADD COLUMN IF NOT EXISTS dividend_yield NUMERIC(10,4);
ALTER TABLE backtest_results ADD COLUMN IF NOT EXISTS backtest_details_compressed BYTEA;
-- walk_forward_results 整表缺失 → 建表见 migrations/2026-10-12_align_code_and_schema.sql

-- ════════════════════════════════════════════════════════════════════
-- 2026-12-19 信号账本（3-1a）：影子账本 signal_log（不关联实盘账户、不建 stock_pool 外键）
-- 迁移脚本：docs/migrations/2026-12-19_signal_log.sql
-- ════════════════════════════════════════════════════════════════════
CREATE TABLE IF NOT EXISTS signal_log (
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
CREATE INDEX IF NOT EXISTS ix_signal_log_run_id ON signal_log (run_id);
CREATE INDEX IF NOT EXISTS ix_signal_log_trade_date ON signal_log (trade_date);
CREATE INDEX IF NOT EXISTS ix_signal_log_ts_code ON signal_log (ts_code);
CREATE INDEX IF NOT EXISTS ix_signal_log_trade_date_strategy ON signal_log (trade_date, strategy_name);
COMMENT ON TABLE signal_log IS '信号账本（影子，3-1a）：幂等键唯一，不关联实盘账户';

-- ════════════════════════════════════════════════════════════════════
-- 2026-12-19 信号胜率对账（3-1b）：signal_outcomes（T+1/T+3/T+5 按 daily_quote 结算）
-- 迁移脚本：docs/migrations/2026-12-19_signal_outcomes.sql
-- ════════════════════════════════════════════════════════════════════
CREATE TABLE IF NOT EXISTS signal_outcomes (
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
CREATE INDEX IF NOT EXISTS ix_signal_outcomes_signal_id ON signal_outcomes (signal_id);
CREATE INDEX IF NOT EXISTS ix_signal_outcomes_trade_date ON signal_outcomes (trade_date);
CREATE INDEX IF NOT EXISTS ix_signal_outcomes_horizon_strategy ON signal_outcomes (horizon_days, strategy_name);
COMMENT ON TABLE signal_outcomes IS '信号胜率对账（3-1b）：T+1/T+3/T+5 按 daily_quote 结算，幂等唯一(signal_id,horizon_days)';

-- ════════════════════════════════════════════════════════════════════
-- 2026-12-19 点时证据账本（5-1）：evidence_log（point_in_time + 原文样本可回源）
-- 迁移脚本：docs/migrations/2026-12-19_evidence_log.sql
-- ════════════════════════════════════════════════════════════════════
CREATE TABLE IF NOT EXISTS evidence_log (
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
CREATE INDEX IF NOT EXISTS ix_evidence_log_signal_id ON evidence_log (signal_id);
CREATE INDEX IF NOT EXISTS ix_evidence_log_trade_date ON evidence_log (trade_date);
CREATE INDEX IF NOT EXISTS ix_evidence_log_ts_code ON evidence_log (ts_code);
CREATE INDEX IF NOT EXISTS ix_evidence_log_type_trade_date ON evidence_log (evidence_type, trade_date);
COMMENT ON TABLE evidence_log IS '点时证据账本（5-1）：point_in_time + 原文样本可回源；pit_status=exact/derived_fallback/missing';

-- ════════════════════════════════════════════════════════════════════
-- 审计表（2026-12-20 归档）：trades_quarantine / trade_corrections
-- 说明：本地镜像误平仓事件审计记录，仅审计用途，不进入 ORM/API/统计口径
-- 迁移脚本：docs/migrations/2026-12-20_audit_tables.sql
-- ════════════════════════════════════════════════════════════════════
CREATE TABLE IF NOT EXISTS trades_quarantine (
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
CREATE TABLE IF NOT EXISTS trade_corrections (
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
COMMENT ON TABLE trades_quarantine IS '本地镜像误平仓隔离记录（仅审计，无 order_id 关联，不计入成交/胜率分母）';
COMMENT ON TABLE trade_corrections IS '镜像状态修复更正记录（仅审计；券商侧事实未独立核实，未回写券商数据）';
