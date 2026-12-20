# 6-2 Dependabot PR 处置记录（2026-12-19）

**背景：** 10 个 Dependabot PR 停在 open（#64、#70–#77），#78 已在 S1 处理。2-1（#168）按 Q8
把三个服务 pin 文件改为**镜像实测的全闭包固定**，并由 `scripts/sync_requirements_lock.py --check`
强制：三服务 pin 同名包版本一致、不得落后于 `uv.lock`、满足 `pyproject.toml` 约束；
根 `uv.lock` / `requirements.lock` 仍为开发/CI/审计真源。

## 1. 处置总表

| PR | 包 | 变更 | 处置 | 说明 |
|---|---|---|---|---|
| #78 | sqlalchemy | 2.1.4 → 2.1.8 | **已关（S1）** | 由 `chore/sqlalchemy-2.1.8`（#167）与原 PR 替换落地；2-1 后 main 三服务 pin 均 2.1.8 |
| #71 | click | 8.5.0 → 8.5.1 | **关闭（被 2-1 覆盖）** | main 三服务 pin 已统一 8.5.1 |
| #77 | annotated-doc | 0.0.5 → 0.0.6 | **关闭（被 2-1 覆盖）** | main pin 已 0.0.7（高于本 PR 目标） |
| #70 | akshare | 1.19.1 → 1.20.37 | 关闭 → 已协调升级（#194，1.20.81） | `@dependabot rebase` 后 CONFLICTING DIRTY（2-1 重写 pin 文件） |
| #72 | openai | 3.36.0 → 3.49.0 | 关闭 → 已协调升级（#195，3.74.1） | 同上 |
| #73 | greenlet | 3.5.2 → 3.5.6 | 关闭 → 已协调升级（#192，3.5.6） | 同上 |
| #74 | websockets | 17.3 → 17.4 | 关闭 → 已协调升级（#192，17.4） | 同上 |
| #76 | pydantic | 2.14.0 → 2.14.3 | 关闭 → 已协调升级（#192，2.14.4） | 同上 |
| #64 | pandas | 2.3.3 → 3.1.1 | **保持 open（受上游阻塞）** | 评估：`vectorbt==1.0.0` 要求 `pandas>=2.0,<3.0`，无 pandas 3.x 可行解（`uv lock --upgrade-package pandas` 保持 2.3.3，见 §3）；已评论说明 |
| #75 | cachetools | 7.2.6 → 8.0.0 | **已关（被 #196 覆盖）** | cachetools 已升级 7.2.6 → 8.0.5（高于本 PR 的 8.0.0），18 项 CI 通过 |

## 2. 过程与依据

- 对 5 个小版本 PR（#70 / #72 / #73 / #74 / #76）评论 `@dependabot rebase`（2026-12-19 02:48–02:49 UTC）。
  Dependabot 更新 head 后 5 个全部变为 `CONFLICTING DIRTY`：2-1 把 pin 文件从部分 pin 改为全闭包固定，
  dependabot 基于旧 context 的单行补丁与 main 冲突；即使不冲突，单文件改动也无法通过
  `sync_requirements_lock.py --check` 的跨服务一致 / 根锁约束。
  → 关闭 5 个，每个关闭评论已说明原因与目标版本（#70 首条评论反引号被 shell 吞导致 `--check` 命令缺失，已补评论）。
- 对 #64、#75 评论说明「大版本暂缓、保持 open 待专项评估」，标签与 PR 保留。
- 对 #71、#77 关闭并说明已被 2-1 覆盖。

## 3. 待协调升级清单（下次按 2-1 流程统一做）

| 包 | 当前 pin | 目标 | 影响服务 | 级别 |
|---|---|---|---|---|
| akshare | 1.19.1 | 1.20.37 | strategy | 小版本 |
| openai | 3.36.0 | 3.49.0 | strategy | 小版本 |
| greenlet | 3.5.3 | 3.5.6 | execution | 补丁 |
| websockets | 17.3 | 17.4 | strategy / execution / ai-scheduler | 补丁 |
| pydantic | 2.14.0 | 2.14.3 | strategy / execution / ai-scheduler | 补丁 |
| pandas | 2.3.3 | 3.1.1 | strategy（根依赖） | **大版本（专项评估）** |
| cachetools | 7.2.6 | 8.0.0 | strategy | **大版本（专项评估）** |

### 2026-12-19 后续进展（已按 Q8 流程落地：三包 + akshare）

- 已升级：**pydantic 2.14.0 → 2.14.4**（pydantic-core 2.50.0 → 2.50.5）、**websockets 17.3 → 17.4**（三服务）、**greenlet 3.5.3 → 3.5.6**（execution）。
  同步更新根 `uv.lock` / `requirements.lock` 与三服务 pin；`python3 scripts/sync_requirements_lock.py --check` 通过
  （189 包；strategy 145 / execution 42 / ai-scheduler 34）；CI lint 同款 `pip install --dry-run` 三条命令均 rc=0。
- 实测（本地各服务 venv 升级到新版本后）：strategy-service **1766 passed / 3 skipped**；execution-service **656 passed**；
  ai-scheduler **275 passed**；`mypy strategy-service/` **0 issues**（189 files）；`ruff check .` 通过。
- 已升级（后续）：**akshare 1.19.1 → 1.20.81**（strategy）。根 `uv.lock` 移除 `akracer` / `jsonpath` / `py-mini-racer`；
  strategy pin 同步移除 `akracer` / `jsonpath`，`py_mini_racer 0.6.0` 换为 `mini-racer 0.14.1`（新 akshare 依赖）→
  strategy pin 145 → 143 条；`--check` 通过（186 包）；`pip install --dry-run -r strategy-service/requirements.pinned.txt` rc=0；
  本地 strategy 全量 **1768 passed / 3 skipped**。附带发现：akshare 1.20.81 使全量测试从 ~45s 加速到 ~20s，暴露 TestClient
  共用限流令牌桶 60/60 的 16 例 429 误伤 → 由 #193 在 `ENV=test` 放宽（生产 60/60 不变）。
- 已升级（后续 2）：**openai 3.36.0 → 3.74.1**（strategy；闭包新增 `httpx2-jsfetch 1.0`，`httpx2 2.18.1` / `httpcore2 2.18.1` / `truststore 0.10.5` 原已在 pin 中；openai 在源码中无 import、仅 pyproject 声明，升级不影响业务代码）。`--check` 通过（190 包；strategy 144 / execution 42 / ai-scheduler 34）；`pip install --dry-run -r strategy-service/requirements.pinned.txt` rc=0；本地 strategy 全量 **1768 passed / 3 skipped**。
- 已升级（后续 3）：**cachetools 7.2.6 → 8.0.5**（strategy；唯一使用点 `services/data_fetcher/cache.py`
  的 `TTLCache(maxsize=256, ttl=3600)`，8.x 下烟测正常）。`--check` 通过（190 包；strategy 144 / execution 42 /
  ai-scheduler 34）；`pip install --dry-run -r strategy-service/requirements.pinned.txt` rc=0；本地 strategy
  全量 **1768 passed / 3 skipped**（cachetools 8.0.5，18.87s）。
- 仍待协调升级：**pandas 3.1.1（#64）——评估结论：暂不可升级（受上游约束阻塞）**。
  `uv lock --upgrade-package pandas` 解析日志：`vectorbt==1.0.0` 要求 `pandas>=2.0,<3.0`，解析器只能保留
  `pandas 2.3.3`（无 pandas 3.x 可行解，锁无变化）；需等 vectorbt 支持 pandas 3 或调整 strategy 依赖后再立项。
  #64 保持 open。

**升级步骤（Q8 单一真源）：** `uv lock --upgrade-package <pkg>`（根锁）→
`python scripts/sync_requirements_lock.py` → 更新三份服务 pin（全闭包固定）→
`python scripts/sync_requirements_lock.py --check` → 全量测试（strategy / execution /
ai-scheduler / shared / contracts）→（如需）重建镜像并容器实测 → PR。
大版本（#64 pandas 3.x、#75 cachetools 8.x）须先评估破坏性变更，不随小版本批量做。

## 4. 验证

- `gh pr list --state open` 仅剩 #64、#75（dependabot）+ 本轮 5-6/6-1/6-3 PR；
  其余 6 个 dependabot PR 已按上表处置。

### 2026-12-20 后续（新开 #206–#210 处置）

- **已协调升级**：**uvloop 0.23.0 → 0.24.0**（execution / ai-scheduler pin；根 uv.lock 0.22.1 → 0.24.0）、**certifi 2026.10.23 → 2026.11.20**（三服务 pin 与根锁同步）。
  另将根 uv.lock 的 **technical 1.6.0 → 1.7.0**（与 strategy pin 对齐）；`technical 1.8.0` 要求 `pandas>=3.0`，与 `vectorbt==1.0.0` 的 `pandas<3.0` 冲突，无法升级。
  `sync_requirements_lock.py --check` 通过（190 包；strategy 144 / execution 42 / ai-scheduler 34）；三个本地 venv 升级后测试：
  strategy 1782 passed / 3 skipped、execution 656 passed、ai-scheduler 275 passed。
- **#207 technical 1.7.0 → 1.8.0**：关闭（阻塞：technical 1.8.0 依赖 pandas>=3.0，与 vectorbt pandas<3 冲突）；当前保持 1.7.0。
- **#210 pandas 2.3.3 → 3.1.2**：关闭（与 #64 同因：vectorbt==1.0.0 要求 pandas>=2.0,<3.0，无 pandas 3.x 可行解）。
- **#64 pandas 2.3.3 → 3.1.1**：已由外部自动化于 2026-12-20 关闭（状态 CLOSED，未合并）；pandas 3.x 仍受 `vectorbt==1.0.0` 的 `pandas<3.0` 阻塞。
- **#208 pamqp 5.0.0 → 6.0.0**：单包升级会与 execution pin 的 `aiormq==7.2.5`（`Requires-Dist: pamqp>=5,<6`）冲突；改为协调升级整栈：**aio-pika 10.2.2 → 10.2.7、aiormq 7.2.5 → 7.2.6（要求 `pamqp>=6,<7`）、pamqp 5.0.0 → 6.0.0**，同步根 `uv.lock`（原 9.6.2/6.9.4/3.3.0）与 `requirements.lock`；`sync_requirements_lock.py --check` 通过；本地 execution venv 升级后 656 passed，并完成 `import aio_pika` 与 pamqp 帧编解码烟测；合并后关闭 #208。
- **#206/#209**：已随依赖升级合并关闭。
