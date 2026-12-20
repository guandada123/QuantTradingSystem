# pandas-ta 硬钉 numba==0.61.2 锁死 pandas 3 / technical 1.8：先核实业务零引用再移除（2026-12-20）

## 现象

- Dependabot #64 / #207 / #210（pandas 2.3.3 → 3.1.x、technical 1.7.0 → 1.8.0）此前被记为「受 `vectorbt==1.0.0` 的 `pandas>=2.0,<3.0` 上限限制，继续观察上游」。
- 复核 PyPI 后发现上游已变：**vectorbt 1.2.2（2026-11-28）已支持 pandas 3**（`pandas>=3.0.3,<4.0` / `numba>=0.66` / `numpy>=2.4.6`）。
- 真正的剩余阻塞是 **`pandas-ta==0.4.71b0`**（最新版，2025-09 后未更新）硬钉 `numba==0.61.2`，与 vectorbt 1.2.2 的 `numba>=0.66` 不可兼得；且 `technical 1.8.0` 要 `pandas>=3.0`、`TA-lib>=0.8.0`。

## 处置（#217 / `04df92a`）

- 核实引用面：`git grep` 业务 `*.py` 中 `vectorbt` / `pandas-ta` / `technical` / `TA-Lib` / `backtrader` / `quantstats` **全部零引用**（仅 `pyproject.toml` 声明 + 镜像清单安装）；本地开发 venv（pandas 3.0.3，未装 vectorbt/pandas-ta/numba/ta-lib）全量测试通过 → 移除 pandas-ta 对业务无影响。
- `pyproject.toml` strategy extra 删除 `pandas-ta>=0.3.14b` → `uv lock --upgrade-package pandas --upgrade-package numpy --upgrade-package vectorbt --upgrade-package numba --upgrade-package technical --upgrade-package ta-lib --upgrade-package akshare --upgrade-package quantstats`：
  **pandas 3.1.2 / numpy 2.5.5 / numba 0.68.1（llvmlite 0.50.0）/ vectorbt 1.2.2 / technical 1.8.0 / ta-lib 0.8.4 / quantstats 0.0.86 / akshare 1.20.82**。
- `strategy-service/Dockerfile`：删除 TA-Lib 系统 C 库（0.6.4 deb）安装段、共享库提取段与 `ta-lib==0.4.28` 源码编译段（含 `numpy==1.26.2` 预装）；**ta-lib 0.8.4 为 manylinux 预编译 wheel，自带 TA-Lib C 库**（实测无 `libta_lib.so` 动态依赖）。
- strategy pin 144 → 154 包：新增 `ta-lib 0.8.4`、jupyter 系 7 个（`fastjsonschema` / `jsonschema` / `jsonschema-specifications` / `jupyter-core` / `nbformat` / `referencing` / `rpds-py`）、补锁 `httptools 0.9.0` / `uvloop 0.24.0` / `watchfiles 1.3.0`（与 execution/ai-scheduler pin 对齐）；移除 `pandas-ta`。
- 镜像重建成功（`pip check` 无 broken）；容器 `pip freeze` 154 包与 pinned **逐项一致**；容器内 `import talib/technical/vectorbt` 与 `talib.RSI` 计算正常；部署后 `/health` 200、`/openapi.json` 62 paths。
- 本地回归：strategy **1788 passed / 3 skipped**（pandas 3.1.2 / numpy 2.5.5）；execution 656 passed；ai-scheduler 275 passed；`mypy strategy-service/` 189 files 0 issues；`ruff check` / `ruff format --check` 通过；`sync_requirements_lock.py --check` 通过（194 包；strategy 154 / execution 42 / ai-scheduler 34）。

## 边界

- 「受上游阻塞」结论必须**锚定证据与时间**（包版本 + `Requires-Dist`）；上游可能已在新版本解除约束，复核前不要沿用旧结论。
- 判断依赖能否删：先 `git grep` 业务代码引用面 + 在「缺该库」的 venv 跑全量测试；不要只看 `pyproject.toml` 里有声明。
- 精准升级用多个 `--upgrade-package`；**不要用全量 `uv lock --upgrade` 或无锁导出覆盖服务 pin** —— 本仓 `uv.lock` 版本可低于服务 pin（pin = 镜像 `pip freeze` 真源，校验只要求 pin ≥ lock），用 uv.lock 全新版本覆盖 pinned 会把 fastapi 0.162→0.139、sqlalchemy 2.1.8→2.0.51 等大量已验证组件降级。
- 移除冲突源（`pandas-ta`）比逐个兼容旧约束改动更小；删依赖时注意 `uv export` 的包名（`curl-cffi`）与服务 pin 旧写法（`curl_cffi`）归一化后再对拍。
