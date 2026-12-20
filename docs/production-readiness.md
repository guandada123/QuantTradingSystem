# QuantTradingSystem 生产就绪检查清单

> 最后更新: 2026-06-10 | P3 阶段完成
>
> ⚠️ **历史文档（2026-06-10 快照）**：下文的测试数（116+）、CI 工作流清单与服务拓扑为当时口径，已过时；
> 当前测试/发布基线见 `README.md` 与 `docs/releases/2026-12-19-rel-0.3.1.md`。
> 2026-12-20 已对文末「待完成（P4 及以后）」逐项复核，见文末《2026-12-20 复核》。

## ✅ 基础设施 (13/13 容器运行)

| 服务 | 状态 | 端口 | 健康检查 |
|------|:--:|------|:--:|
| strategy-service | ✅ | 8000 | /health |
| execution-service | ✅ | 8001 | /health |
| ai-scheduler | ✅ | 8002 | /health (HEALTHCHECK) |
| dashboard (nginx) | ✅ | 3000 | /index.html |
| postgres+TimescaleDB | ✅ | 5432 | pg_isready |
| redis | ✅ | 6379 | - |
| questdb | ✅ | 8812/9000 | - |
| rabbitmq | ✅ | 5672/15672 | - |
| elasticsearch | ✅ | 9200 | - |
| logstash | ✅ | 5044 | - |
| kibana | ✅ | 5601 | - |
| prometheus | ✅ | 9090 | /-/healthy |
| grafana | ✅ | 3001 | /api/health |

## ✅ K8s 部署就绪 (21 个 Manifest, 45+ 资源)

### 核心资源
- [x] Namespace `quant-trading`
- [x] ConfigMap (系统参数)
- [x] Secret (密钥安全存储)
- [x] 全量 Deployment/StatefulSet/Service

### 高可用
- [x] HPA ×3 (strategy 2-6, execution 2-6, scheduler 2-4)
- [x] PDB ×6 (最小1可用)
- [x] RollingUpdate (zero-downtime)
- [x] InitContainer (启动依赖等待)

### 安全加固
- [x] NetworkPolicy (16条，微服务间最小权限)
- [x] RBAC (ServiceAccount + Role + RoleBinding)
- [x] ResourceQuota (CPU 16-32, MEM 32-64Gi)
- [x] LimitRange (默认 500m/512Mi)
- [x] SecurityContext (non-root container)
- [x] Ingress TLS 支持
- [x] 安全头部 (X-Content-Type-Options, X-Frame-Options, X-XSS-Protection)

### 持久化
- [x] PVC ×6 (postgres 10G, questdb 20G, redis 1G, rabbitmq 1G, es 20G, prometheus 20G, grafana 5G)

### 监控
- [x] Prometheus 7个 scrape targets
- [x] AlertManager 13条告警规则 (6组)
- [x] Grafana 3个仪表盘 + 自动数据源
- [x] ELK 日志采集链路完整

## ✅ 风控系统验证

| 检查项 | 状态 | 阈值 |
|--------|:--:|------|
| 单股最大仓位 | ✅ | 30% |
| 最大持仓数 | ✅ | 3只 |
| 止损线 | ✅ | -8% |
| 止盈线 | ✅ | +30% |
| 日亏损上限 | ✅ | -5% |
| 熔断器 | ✅ | 连续3次止损，冷却30分钟 |
| 飞书告警 | ✅ | 3服务 × 差异化速率限制 |

## ✅ 测试覆盖

| 测试类型 | 文件 | 通过 | 总数 |
|----------|------|:--:|:--:|
| 执行服务单元测试 | execution-service/tests/ | 50 | 50 |
| 策略服务单元测试 | strategy-service/tests/ | - | - |
| 风控控制器测试 | tests/test_risk_controller.py | 18 | 18 |
| 飞书告警测试 | tests/test_feishu_alerts.py | 17 | 17 |
| E2E集成测试 | tests/test_e2e.py | 31 | 31 |
| **总计** | | **116+** | |

## ✅ CI/CD

| 工作流 | 触发条件 | 内容 |
|--------|---------|------|
| Build & Release | `v*` tag push | 构建4个镜像 → GHCR |
| Unit Test | main push/PR | strategy 测试 + 覆盖率 |
| E2E Test | main push/PR | Docker Compose → E2E 测试 |

## ✅ 飞书告警全链路

- [x] execution-service: 订单成交/拒绝/风控/持仓/日汇总/系统异常告警
- [x] strategy-service: 止损/止盈/风险/AI成本/信号/回测告警
- [x] ai-scheduler: 服务宕机/恢复/健康状态报告
- [x] 速率限制差异化（60s / 无限制 / 300s）
- [x] 告警卡片格式验证 (interactive card)

## ⚠️ 待完成 (P4 及以后)

### 实盘对接
- [ ] MiniQMT 接口联调（需物理连接同花顺）
- [ ] 实盘账户对接测试
- [ ] 交易所时段限制验证

### 安全增强
- [ ] Kubernetes Secrets 加密 (Sealed Secrets / External Secrets)
- [ ] PodSecurityStandards `restricted` 基线
- [ ] OPA/Gatekeeper 策略准入
- [ ] 镜像签名验证 (Cosign)
- [ ] 审计日志收集

### 灾备
- [ ] PostgreSQL 主从复制
- [ ] Redis Sentinel/Cluster
- [ ] 跨区域备份
- [ ] 灾难恢复演练

---

## 🔎 2026-12-20 复核（P4 待办逐项）

> 复核依据：当前本机 compose 运行态、`docs/releases/2026-12-19-rel-0.3.1.md`、`docs/account-source-map.md`、
> `docs/indicator-caliber-decisions.md`、`shared/trading_calendar.py`、helm 渲染契约。
> 结论：以下 12 项均属 **P4 外部条件待办**，不在 44 项实施计划范围内，本机无执行条件
> （需同花顺 QMT 物理终端 / 实际 K8s 集群 / 灾备基础设施），本次维持「未开始」，不阻塞当前运行。

### 实盘对接
| 项目 | 状态 | 依据 / 阻塞 |
|---|---|---|
| MiniQMT 接口联调（需物理连接同花顺） | 未开始 | 需要同花顺 QMT 终端与券商侧物理连接；当前 execution-service 为数据库模拟成交路径（不调用 MiniQMTConnector），本机无此环境 |
| 实盘账户对接测试 | 未开始（按决定不绑实盘） | 3-1/3-2 保持账户无关影子账本（shadow_only、trading_allowed 恒 False）；实盘账本只读约束（`docs/account-source-map.md` §5） |
| 交易所时段限制验证 | 部分完成 | `shared/trading_calendar.py` 已提供交易日/时段模型（4-6）；`ALLOW_OFF_HOURS_TRADING=false` 已在 compose / k8s / helm 对齐（2-6）；真实券商时段拒单验证依赖 MiniQMT 联调 |

### 安全增强
| 项目 | 状态 | 依据 / 阻塞 |
|---|---|---|
| Kubernetes Secrets 加密（Sealed Secrets / External Secrets） | 未开始 | 渲染层已挂 `quant-secrets` + `quant-config`（`JWT_SECRET_KEY` / `API_KEYS` / `STRATEGY_SERVICE_API_KEY`，1-3/1-4）；集群侧加密方案未部署 |
| PodSecurityStandards `restricted` 基线 | 未开始 | 需集群准入配置 |
| OPA/Gatekeeper 策略准入 | 未开始 | 需集群准入配置 |
| 镜像签名验证（Cosign） | 未开始 | 需镜像签名基础设施 |
| 审计日志收集 | 未开始 | 需集群侧集中日志采集 |

### 灾备
| 项目 | 状态 | 依据 / 阻塞 |
|---|---|---|
| PostgreSQL 主从复制 | 未开始 | 本机 compose 为单实例；已有手动 `pg_dump` 备份（迁移前备份在 `.quant-desk/artifacts` 与 `docs/migrations/`） |
| Redis Sentinel/Cluster | 未开始 | 本机 compose 为单实例 |
| 跨区域备份 | 未开始 | 仅本机/工作区备份 |
| 灾难恢复演练 | 未开始 | 需演练窗口与独立环境 |
