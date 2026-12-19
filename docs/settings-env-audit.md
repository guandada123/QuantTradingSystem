# settings 未注入字段与依赖更新边界记录（6-5，2026-12-19）

> 性质：只读审计记录，不新增配置项、不改业务行为。对象：`strategy-service/core/config.py::Settings`（31 个字段）与当前 compose 注入情况。

## 1. Settings 字段注入情况

- `Settings` 共 **31** 个字段。
- 通过 `docker-compose.yml` 的 `strategy-service.environment` 注入 **8** 个：
  `AUTO_EXECUTE_SIGNALS`、`DATABASE_URL`、`DEEPSEEK_API_KEY`、`EXECUTION_API_KEY`、`FEISHU_WEBHOOK`、`RABBITMQ_URL`、`REDIS_URL`、`TUSHARE_TOKEN`。
- 未注入 **23** 个（均有代码内默认值）：
  `APP_NAME`、`APP_VERSION`、`DEBUG`、`REDIS_SENTINEL_HOSTS`、`REDIS_SENTINEL_SERVICE_NAME`、`REDIS_SENTINEL_SOCKET_TIMEOUT`、`AKSHARE_ENABLED`、`QTS_DATA_SOURCE`、`TDX_CONNECTOR_URL`、`TDX_MCP_CMD`、`GLM_API_KEY`、`KIMI_API_KEY`、`MINIMAX_API_KEY`、`MAX_POSITION_RATIO`、`MAX_TOTAL_POSITIONS`、`STOP_LOSS_RATIO`、`TAKE_PROFIT_RATIO`、`MAX_DAILY_LOSS`、`AI_BUDGET_TOTAL`、`EXECUTION_SERVICE_URL`、`BACKTEST_START_DATE`、`BACKTEST_MIN_SHARPE`、`CACHE_TTL_SECONDS`。

## 2. 其中被业务代码读取的 5 个字段

| 字段 | 默认值 | 读取位置 |
|---|---|---|
| `QTS_DATA_SOURCE` | `"tushare"` | `strategy-service/api/config.py:33` |
| `TDX_CONNECTOR_URL` | `None` | `strategy-service/api/config.py:40` |
| `TDX_MCP_CMD` | `None` | `strategy-service/api/config.py:41` |
| `EXECUTION_SERVICE_URL` | `"http://execution-service:8001"` | `strategy-service/api/execution.py:187` |
| `CACHE_TTL_SECONDS` | `86400` | `strategy-service/services/data_fetcher/cache.py:30` |

其余 18 个字段在当前 `strategy-service` 业务代码中无直接读取（含风控阈值、回测展示默认值、多模型密钥与 Redis Sentinel 等，均在各自未启用路径或脚本中使用），保持默认值即可。

另：`CORS_ORIGINS`（`strategy-service/main.py:412`）与 `DEEPSEEK_BASE_URL` 不经过 `Settings` 模型，由环境变量直接读取；二者已在 2-5 中补入 `.env.example` 并由 compose 注入。

## 3. 依赖更新覆盖边界

`.github/dependabot.yml` 当前只配置了：

- `pip`（仅根 `pyproject.toml` 的直接依赖）
- `docker`（根目录）
- `github-actions`（monthly）

因此**不覆盖**镜像构建真源文件：`strategy-service/requirements.pinned.txt`、`execution-service/constraints.txt`、`ai-scheduler/constraints.txt`。这些文件的升级需人工发起并经 CI（锁审计 / 镜像构建 / 回归测试）验证；Dependabot 的 open PR 不能自动代表 pinned 依赖已升级。

## 4. 结论

- 不新增 `Settings` 字段注入或配置复杂度（6-5 原要求仅为记录）。
- 未注入字段均走代码默认值，不存在「未注入即崩溃」路径；如需调整数据源或缓存 TTL，再按需通过环境变量覆盖。
