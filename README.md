# QuantTradingSystem - A股量化交易系统

[![Test & Lint](https://github.com/guandada123/QuantTradingSystem/actions/workflows/test.yml/badge.svg)](https://github.com/guandada123/QuantTradingSystem/actions/workflows/test.yml)
[![Python 3.12](https://img.shields.io/badge/python-3.12-blue.svg)]()

基于微服务架构的AI驱动A股量化交易系统，集成DeepSeek多智能体分析、Tushare实时行情、回测引擎和Web端仪表盘。

## 系统架构

```
┌─────────────────────────────────────────────────────┐
│  QuantTradingSystem V2.0                            │
├─────────────────────────────────────────────────────┤
│  策略研究服务 (FastAPI)         交易执行服务          │
│  ├─ Tushare/AKShare数据源      ├─ MiniQMT接口       │
│  ├─ 12种策略（11基础+COMBO）    ├─ 订单管理           │
│  ├─ DeepSeek AI多智能体分析     └─ 风险控制           │
│  ├─ AI模型智能调度器                                 │
│  └─ WebSocket实时推送                                │
├─────────────────────────────────────────────────────┤
│  Web前端 (Vue3+ECharts+Nginx)                       │
│  ├─ 账户展示 / 交易分析 / AI选股 / 每日复盘          │
│  └─ 实时指数行情 (每3秒推送)                         │
├─────────────────────────────────────────────────────┤
│  基础设施 (Docker Compose)                          │
│  PostgreSQL/QuestDB/Redis/RabbitMQ/ELK/Prometheus   │
└─────────────────────────────────────────────────────┘
```

## 快速启动

### 策略服务（必须）
```bash
pip install -e ".[strategy,shared,dev]"
cd strategy-service
uvicorn main:app --host 0.0.0.0 --port 8000
```
访问 http://localhost:8000/docs 查看API文档

### 前端（可选）
```bash
cd dashboard
python3 -m http.server 3000
```
访问 http://localhost:3000

### Nginx托管（推荐，需先安装nginx）
```bash
brew install nginx
nginx -c /path/to/monitoring/nginx-local.conf
```
访问 http://localhost:3000（自动代理API和WebSocket）

## 环境变量

复制 `.env.example` 为 `.env`，填入密钥：

| 变量 | 说明 | 获取地址 |
|------|------|---------|
| TUSHARE_TOKEN | A股行情数据 | https://tushare.pro |
| DEEPSEEK_API_KEY | AI分析模型 | https://platform.deepseek.com |
| FEISHU_WEBHOOK | 飞书告警通知 | 飞书群机器人 |

## API端点（共96个：strategy 62 / execution 23 / ai-scheduler 11）

| 分组 | 端点 | 说明 |
|------|------|------|
| 📈 股票数据 | `GET /api/v1/stocks/realtime/{ts_code}` | 个股实时行情 |
| | `GET /api/v1/stocks/index/realtime` | 指数实时行情 |
| 🤖 AI分析 | `POST /api/v1/ai/analyze` | 多智能体分析 |
| | `POST /api/v1/ai/scan` | AI全市场选股 |
| | `POST /api/v1/ai/review` | AI复盘 |
| 📊 回测 | `POST /api/v1/backtest/run` | 策略回测 |
| | `POST /api/v1/backtest/walk-forward` | 前进分析（Walk-Forward） |
| | `GET /api/v1/backtest/` | 回测结果列表 |
| 💰 账户 | `GET /api/v1/account/summary` | 账户概要 |
| | `GET /api/v1/account/positions` | 持仓列表 |
| 📋 交易 | `GET /api/v1/trades/stats` | 交易统计 |
| 💬 WebSocket | `ws://localhost:8000/ws` | 实时行情推送 |

完整 96 个端点清单见 `docs/api/README.md` 与 `docs/api/*.json`（按 OpenAPI `paths` 路径计数）。

账户与持仓数据来源（`REAL_001`/`SIM_001` ↔ Claw 组合文件、同步链路、隔离审计记录与影子边界）见 `docs/account-source-map.md`。

## AI模型调度

系统根据任务复杂度自动选择Flash或Pro模型，降低使用成本：

| 任务 | 模型 | 成本系数 |
|------|------|---------|
| 数据清洗/指标计算 | Deepseek-V4-Flash | 0.06x |
| 新闻情绪分析 | DeepSeek-V3.2 | 0.29x |
| 多智能体辩论/模式识别 | Deepseek-V4-Pro | 0.16x |
| 策略优化 | GLM-5.1 | 1.06x |

## 测试

本地 `make test` 排除依赖部署栈的根目录端到端、契约和性能测试。执行服务单测使用测试数据库并禁止外部通知。旧版监控查询可能执行镜像平仓，禁止对运行中的业务服务运行这些测试。端到端测试仅在独立托管的持续集成环境执行。

- `GET /api/v1/risk/check/{ts_code}` 和 `GET /api/v1/risk/monitor` 固定预览，不写事件、发通知、修改熔断或平仓。监控保留 `alerts` 和 `executed` 字段，后者为空。
- 订单、持仓与每日摘要按管理器账户过滤。摘要中的 `unlinked_count` 统计当日 `order_id` 为空的成交，相关金额仍计入合计。该字段不能证明券商成交状态。
- 发布前检查 `orders.trigger_price` 列是否存在。旧库对应迁移见 `docs/migrations/2026-12-15_order_trigger_price.sql`。

`GET /api/v1/risk/events` 按服务默认账户过滤后再排序和分页，不接受查询参数切换账户。`risk_events_total` 按执行服务成功提交的风险事件计数（类型与级别沿用 `event_type` 和 `level`），不计查询、提交失败、外部直接写库或历史记录。该进程计数不能替代数据库对账，指标写入失败会记录异常但不会重试已提交的事件。部署需包含 `execution-service/core/risk_metrics.py`。熔断指标表示内存标志，不代表订单一定被拦截。

```bash
cd strategy-service
pytest tests/ -v          # strategy-service 1769 个测试用例（最近本地结果：1766 passed, 3 skipped）
```

## 技术栈

- **后端**: Python 3.12+（容器 3.12.13，本地开发 3.13） / FastAPI / Uvicorn
- **数据**: Tushare / AKShare / 通达信
- **AI**: DeepSeek / Kimi / GLM / MiniMax
- **前端**: HTML5 / Vue3 / ECharts / WebSocket
- **部署**: Docker / Docker Compose / Nginx
- **监控**: Prometheus / Grafana / ELK Stack
