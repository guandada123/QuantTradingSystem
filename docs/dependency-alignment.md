# 依赖对齐与镜像固定（2-1，2026-12-19）

## 背景

2026-10 至 11 月间 Dependabot 多次直接改动服务 pin 文件的顶层版本（fastapi 0.143→0.162、
sqlalchemy 2.1.4→2.1.8、openai 3.28→3.36、anthropic 1.13→2.3、websockets 17.2→17.3 等），
但**镜像从未重建**：重建前运行中的镜像分别构建于 2026-10-17（execution/ai-scheduler）与
2026-11-27（strategy），源码以 bind mount 挂载只能看到新代码，**看不到新依赖**。
同时 strategy 的 `requirements.pinned.txt` 只锁 35 个顶层包，其余 112 个传递依赖每次重建
都会自由解析（含多个已知 CVE 版本：soupsieve 3.0.4、dnspython 2.9.0、opentelemetry-api 1.45.1）。

## 全量比对（重建前容器实际包 vs pin 文件）

| 服务 | 容器实际包 | pin 条目 | 版本不一致（pin 领先容器） | pin 有但未安装（陈旧） | 未锁的传递依赖 |
|---|---:|---:|---:|---:|---:|
| strategy-service | 147 | 35 | 8 | 0 | 112 |
| execution-service | 42 | 45 | 16 | 4 | 1 |
| ai-scheduler | 34 | 37 | 11 | 4 | 1 |

**strategy 版本不一致 8 项**：anthropic 1.13.0→2.3.0、cachetools 7.2.1→7.2.6、
fastapi 0.143.0→0.162.0、openai 3.28.0→3.36.0、pydantic-settings 2.15.0→2.16.2、
pymongo 4.18.3→4.19.0、sqlalchemy 2.1.4→2.1.8、websockets 17.2→17.3。

**execution 版本不一致 16 项**：aio-pika 9.6.2→10.2.2、aiormq 6.9.4→7.2.5、
anyio 4.15.1→4.16.0、certifi 2026.7.22→2026.10.23、fastapi 0.143.0→0.162.0、
httptools 0.8.0→0.9.0、multidict 7.1.0→7.2.1、pamqp 3.3.0→5.0.0、pycparser 3.11→3.12、
pydantic-settings 2.15.0→2.16.2、sqlalchemy 2.1.4→2.1.8、starlette 1.7.0→1.10.0、
typing-inspection 0.4.4→0.4.5、uvloop 0.22.1→0.23.0、watchfiles 1.2.0→1.3.0、websockets 17.2→17.3。

**ai-scheduler 版本不一致 11 项**：anyio 4.15.1→4.16.0、certifi 2026.7.22→2026.10.23、
fastapi 0.143.0→0.162.0、httptools 0.8.0→0.9.0、pycparser 3.11→3.12、
pydantic-settings 2.15.0→2.16.2、starlette 1.7.0→1.10.0、typing-inspection 0.4.4→0.4.5、
uvloop 0.22.1→0.23.0、watchfiles 1.2.0→1.3.0、websockets 17.2→17.3。

**陈旧约束 4 项（Q9 已核实）**：execution/ai-scheduler 的 `constraints.txt` 里
`ecdsa==0.19.2`、`pyasn1==0.6.5`、`rsa==4.9.1`、`six==1.17.0` 是 python-jose 时代遗留。
重建前在 `quant-execution` / `quant-ai-scheduler` 容器内 `pip show ecdsa pyasn1 rsa six`
均无输出（未安装），本次全部删除；strategy 的 `six` 是 html5lib/python-dateutil 的真实传递依赖，
已随全闭包锁入。

## Q8 单一真源决策（采用计划建议）

| 层 | 真源 | 用途 |
|---|---|---|
| 服务级 | `strategy-service/requirements.pinned.txt`（`-r`）、`execution-service/constraints.txt` 与 `ai-scheduler/constraints.txt`（`-c`） | **镜像构建真源**，全量闭包锁定 |
| 根级 | `uv.lock` → 派生 `requirements.lock` | 开发 / CI 测试环境 / OSV 审计真源 |
| 审计 | CI `lock-audit` 同时扫根锁（`audit_locks.py`）与三个服务 pin（`scripts/audit_service_pins.py`，S2） | 防单一层漏扫 |

不强行把两套文件改成同一版本（根锁覆盖全 extras、解析更旧）；但新增门禁保证三层不漂移：

`python3 scripts/sync_requirements_lock.py --check` 现在同时校验：
1. `requirements.lock` 与 `uv.lock` 一致（原有）；
2. 三个服务 pin 文件格式合法、无同名冲突；
3. **跨服务一致**：同一包在多个服务 pin 中版本必须相同（当前共同包 0 冲突）；
4. **不得落后于 `uv.lock`**：共同包的服务 pin 版本不得低于根锁（防「只升根锁、镜像落后」）；
5. 满足 `pyproject.toml` 对应 extras（+`shared`）的版本约束。

## 处理与重建（2026-12-19）

1. **全闭包 pin**：
   - `strategy-service/requirements.pinned.txt`：35 条 → **145 条**（重建后镜像 `pip freeze` 全量闭包；
     保留 `PyJWT[crypto]`、`uvicorn[standard]` extras 写法；`ta-lib==0.4.28` 不入清单——由 Dockerfile
     builder 阶段固定版本源码编译，PyPI 无 Linux wheel，CI 对清单做 `pip install --dry-run` 时不能包含它）。
   - `execution-service/constraints.txt`：45 → **42 条**（删 4 条陈旧 + 增 `opentelemetry-api==1.46.2`，
     其余为闭包对齐升级）。
   - `ai-scheduler/constraints.txt`：37 → **34 条**（同上）。
2. **共同包对齐**：strategy 新闭包解析到的较新传递依赖同步到 execution/ai-scheduler：
   starlette 1.11.1、cryptography 51.0.1、charset-normalizer 3.5.3、click 8.5.1、idna 3.22、
   annotated-doc 0.0.7、urllib3 2.8.1、multidict 7.3.0（execution）、greenlet 3.5.3（execution，同时对齐根锁）；
   新增 `opentelemetry-api==1.46.2`（fastapi 0.162 传递依赖）。
3. **重建 4 个业务镜像**（与 `build.yml` matrix 一致）：
   - `docker compose --profile microservices build strategy-service execution-service ai-scheduler`
   - `docker build -f dashboard/Dockerfile -t quanttradingsystem-dashboard:verify-2-1 dashboard`
   - 三个 Python 镜像 `pip check` 均为 `No broken requirements found.`
4. **重建容器**：`docker compose --profile microservices up -d --no-deps --no-build strategy-service execution-service ai-scheduler`
   后三者 `healthy`，`/health` 均 200。

## 重建后验证

| 项 | 结果 |
|---|---|
| 镜像闭包 vs pin | strategy 145（+Dockerfile 的 ta-lib 0.4.28） / execution 42 / ai-scheduler 34 **逐项一致，无差异** |
| 跨服务共同包冲突 | **0** |
| strategy 容器关键版本 | fastapi 0.162.0、SQLAlchemy 2.1.8、starlette 1.11.1、pydantic 2.14.0、uvicorn 0.54.0、websockets 17.3 |
| execution 容器关键版本 | fastapi 0.162.0、SQLAlchemy 2.1.8、starlette 1.11.1、aio-pika 10.2.2 |
| ai-scheduler 容器关键版本 | fastapi 0.162.0、starlette 1.11.1、redis 8.1.0、httpx 0.28.1 |
| 真实 PG 连接（防静默 SQLite） | strategy `driver=postgresql+psycopg2 host=postgres db=quant_trading`；`daily_quote` 3,394,239 行、latest=2026-12-18；execution 同 driver、同行数 |
| dashboard 镜像 | 容器内 `127.0.0.1`: index.html / app.spa.js / js/orders.js / style.css / manifest.json 全部可访问 |
| 真实依赖升级带来的安全修复 | soupsieve 3.0.4→4.1.5、dnspython 2.9.0→2.9.2、opentelemetry-api 1.45.1→1.46.2（均命中过 OSV 告警） |

> 注意：`starlette` 在 strategy 闭包为 1.11.1；execution/ai-scheduler 已同步为 1.11.1（fastapi 0.162 与
> starlette 1.11.1 组合经 `pip check` 与三服务测试验证）。

## 回滚

- 镜像：checkout 旧 commit 后用其 pin 文件重新 `docker compose build` / `docker build` 即可；
  重建前容器 `pip freeze` 快照仅作审计对照（`/tmp/qts-2-1/*.old.txt`，临时目录不入库）。
- pin 文件回滚：直接 revert 本 PR；`docs/dependency-alignment.md`、`scripts/sync_requirements_lock.py`
  与 `tests/test_sync_requirements_lock.py` 一并回退。
