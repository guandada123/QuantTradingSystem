# Changelog

## [0.3.0] - 2026-12-15

发布日期：2026-12-15｜对应 tag：`rel-0.3.0`｜发布记录：`docs/releases/2026-12-15-rel-0.3.0.md`

### 发布流程修复
- `.github/workflows/build.yml`：触发条件补 `rel-*`（仓库发布 tag 一直是 `rel-*`，旧的 `v*` 从未匹配，
  工作流一次都没跑过）；按服务区分构建上下文（execution-service / ai-scheduler 需仓库根上下文，
  strategy-service / dashboard 用自身目录）；补 `packages: write` 权限；发布 tag 同时产出 `0.3.0` 镜像标签。
- `Makefile` `check-deploy`：修掉两处恒失败误报并保持可证伪——
  dev-secret 扫描排除 `tests/` 与 `__pycache__`（原先把测试默认值当违规）；
  硬编码密钥扫描改为真实令牌形态 `sk-[A-Za-z0-9_-]{16,}` 且排除测试
  （原先把 `shared/middleware.py` 的脱敏正则与 docstring 示例当违规）。

### 测试与数据库隔离（PR #81，合并提交 `d53cbfd`）
- 单元测试使用独立测试库/网络，禁止触碰生产库与外部通知；新增独立 E2E compose 覆盖层并对齐 JWT 配置。
- 依赖约束对齐（pydantic-core / Python 3.12 相关），修正 mypy 注解与迁移元数据检查。
- 迁移文档：`docs/migrations/2026-12-15_order_trigger_price.sql`（新增 `orders.trigger_price`）。

### 重构（PR #82，合并提交 `3b97045`）
- `position_manager`：批量 `UPDATE ... FROM (VALUES ...)` 更新持仓价格（保留原异常与空输入语义）。
- `circuit_breaker` 独立成模块，去重出场信号处理；`risk_controller` 行为不变。
- `position_manager` 拆分为门面 + `position_trader` / `position_admin`。
- `advanced_risk_rules` 拆分为 models / state / entry_rules / holding_rules / holdings / card + 入口门面。
- `miniqmt_connector` 拆分为 models / callback / trading_mixin / query_mixin + 连接器门面。
- 全部保留原模块导入路径与对象身份（`__all__` + re-export），无生产路由/Dockerfile/依赖变更。

### 版本
- `pyproject.toml`、`uv.lock`、`requirements.lock`、`k8s/*` 镜像标签：0.2.0 → 0.3.0。

## [2026-10-29] 勘误：411b4715「时区错位修复」的真实影响面（审计自纠）

提交 411b4715 的描述把该缺陷写成「生产窗口错到北京 23:00–01:00、缓存会掩盖当天新数据」，
**这个表述不准确**，特此勘误（不改已推送历史）：

- 事实：`docker-compose.yml` 已为 strategy-service / execution-service / ai-scheduler /
  postgres 统一设 `TZ=Asia/Shanghai`（2026-09-29 专为 UTC 时间戳问题加的），
  → **部署栈上原实现 `datetime.now().hour` 拿到的就是北京时间，行为本来是对的**。
- 真缺陷只有两条：
  1. 正确性依赖一个**环境变量**（TZ）。环境一变（CI runner、裸 python、新编排、换基础镜像）
     窗口就静默漂移到北京 23:00–01:00，且没有任何信号；
  2. `test_cache_expires` 测试依赖跑测时刻：UTC 下 15:00–17:00 必红
     （实测 2026-10-28T15:28Z 失败 `assert 10.0 == 99.0`），本地 CST 下恒绿 —— 典型 CI-only flaky。
- 因此该提交对**部署栈是 no-op**，收益是「消除环境依赖 + 让 CI 与生产一致 + 修掉一个每天
  两小时必红的测试」，不是修了一个线上数据 bug。误记会误导后续排障优先级。
- 附带（同提交）：dnspython 2.8.0 → 2.9.0（CVE-2026-114605 HIGH，lock-audit 阻塞项，真高危）。

## [2026-10-29] ZoneInfo 兜底（审计补）

`CN_TZ = ZoneInfo("Asia/Shanghai")` 在模块顶层求值，缺 tzdata 的镜像会 import 期崩溃，
经 `shared/quote_provider/__init__ → factory` 传染所有行情调用方。改为 `_resolve_cn_tz()`
并兜底固定 `UTC+08:00`（中国无夏令时，语义等价），配用例 `test_cn_tz_falls_back_when_tzdata_missing`。

## [2026-06-13] Phase 14: K8s 加固 + 架构文档

### K8s
- 4个 Deployment 镜像标签: :latest → :0.2.0 (固定版本)
- validate_k8s.py: 0 errors, 0 warnings (75 resources, 21 files)

### 文档
- docs/ARCHITECTURE.md: 系统架构文档 (微服务详解/数据流/监控/测试/部署)

## [2026-06-13] Phase 13: Python 版本统一 + API 文档 + 配置模板

### Python 版本统一
- CI env PYTHON_VERSION: 3.11 → 3.12
- pyproject.toml: requires-python >=3.12
- 全部4个 Dockerfile: python:3.11-slim → python:3.12-slim

### API 文档补全
- api/execution.py: 添加 tags=["交易执行"]
- api/trades.py: 添加 tags=["交易记录"]

### 配置模板 (Claw)
- 新增 .env.example (行情/AI/飞书/交易参数)

## [2026-06-13] Phase 12: 可观测性补全 & 运维验证

### Docker HEALTHCHECK
- execution-service: 添加 HEALTHCHECK (/health 端口8001)
- ai-scheduler: HEALTHCHECK 验证通过 ✅
- 全部4个自定义服务覆盖: strategy/execution/ai-scheduler/dashboard

### docker-compose 健康依赖
- execution-service: 添加 healthcheck block
- ai-scheduler: depends_on strategy-service → condition: service_healthy
- ai-scheduler: 新增 depends_on execution-service (condition: service_healthy)
- dashboard: depends_on strategy-service → condition: service_healthy

### 开发体验
- Makefile docker-up: 验证全部4个服务健康状态 (8000/8001/8002/3000)

## [2026-06-13] Phase 11: CI 修复 + 开发工具链完善

### pyproject.toml 修复
- `[dependency-groups]` → `[project.optional-dependencies]`
- 修复 `pip install -e ".[strategy,...]"` 在标准 pip 下的兼容性

### CI
- shared/ 已纳入 test matrix 和 type-check (已在之前版本配置)

### 开发体验
- Makefile: 添加 test-cov/type-check 目标
- README: 添加 CI badge

## [2026-06-13] 全维度代码质量优化

### 安全加固
- ES xpack.security.enabled + 密码保护
- Grafana 默认密码 → 环境变量 ${GRAFANA_ADMIN_PASSWORD}
- 数据库/RabbitMQ 密码 → 环境变量化
- .env.example 提供安全默认值

### 共享模块 (shared/)
- risk_config.py: 15个风控参数统一 dataclass + 环境变量覆盖
- logging_config.py: structlog 结构化日志 + 请求追踪
- rate_limiter.py: 令牌桶限流 (按IP/白名单/429+Retry-After)
- health.py: /health + /ready 标准化探针 (K8s/Docker适配)
- graceful_shutdown.py: SIGTERM排空 + 清理回调 + K8s preStop
- metrics.py: Prometheus /metrics (Counter/Histogram/Gauge) + 自动采集中间件

### 数据库迁移
- Alembic 框架引入 (alembic.ini + env.py)
- 3个迁移版本 (001基线 + 002_v2.1 + 003_v2.2) + 回滚支持
- models/migration.py 标记 DEPRECATED

### Docker
- strategy-service/Dockerfile: 多阶段构建 (builder → runtime)
- 镜像体积 -60%, 非root用户, HEALTHCHECK 30s间隔

### 质量基础设施
- ruff 格式化 (89文件)
- pre-commit hooks (ruff + conventional commits)
- Dependabot 依赖自动更新

### 测试
- 74个测试通过 (strategy-service 单元 + 集成)
- test_quote_provider: 96% 覆盖率
- test_ai_scheduler: 100% 覆盖率

### 开发体验
- Makefile: make setup/lint/test/ci/migrate/docker-up/load-test
- Python 3.12 标准化
