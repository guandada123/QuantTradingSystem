# ═══════════════════════════════════════════════════════
# QuantTradingSystem — strategy-service
# Multi-stage build: ~60% smaller image, faster deploys
# ═══════════════════════════════════════════════════════

# ──── Stage 1: Builder ────
FROM python:3.12-slim AS builder

WORKDIR /build

# 安装编译工具（仅在 builder 中使用）
RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc g++ make curl \
    && rm -rf /var/lib/apt/lists/*

# 2026-12-20：移除 TA-Lib 系统 C 库安装与 `ta-lib==0.4.28` 源码编译段。
#   ta-lib 0.8.4（PyPI）提供 manylinux 预编译 wheel（扩展自带 TA-Lib C 库，
#   实测无 libta_lib.so 运行时依赖），随 requirements.pinned.txt 直接安装即可。
#   旧段固定 `numpy==1.26.2` + 源码编译 ta-lib 0.4.28，无法与 pandas 3 / numpy 2.5 共存。

# 安装 Python 依赖到虚拟环境（便于整体拷贝）
RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

# 安装业务依赖 —— **版本锁定**（2026-10-11 加）
#   🔴 原来是 `pip install fastapi uvicorn …`（**不带版本**）→ 每次重建都拉最新版。
#   2026-10-11 重建时 SQLAlchemy 漂到 2.1：其 `postgresql://` 默认 DBAPI 变为 psycopg(v3)，
#   而镜像只装 psycopg2-binary → create_engine 抛 ModuleNotFoundError 被裸 except 吞掉
#   → **服务静默改用 SQLite**（读写全指向错误目标）。已修复并复盘。
#   现从 requirements.pinned.txt 安装（版本取自"已验证可用"的镜像），末尾 pip check 兜底。
COPY requirements.pinned.txt .
RUN pip install --no-cache-dir -i https://pypi.tuna.tsinghua.edu.cn/simple \
    -r requirements.pinned.txt \
    && pip check


# ──── Stage 2: Runtime ────
FROM python:3.12-slim AS runtime

WORKDIR /app

# 仅安装运行时系统库（无编译工具）
RUN apt-get update && apt-get install -y --no-install-recommends \
    libgomp1 \
    curl \
    && rm -rf /var/lib/apt/lists/*

# 从 builder 拷贝完整的 Python 虚拟环境
COPY --from=builder /opt/venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

# 拷贝源码（最后一步，变更最频繁的层放最后）
COPY . .

# 非 root 用户运行（安全加固）
RUN useradd --create-home --no-log-init appuser
USER appuser

EXPOSE 8000

# 健康检查
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD curl -f http://localhost:8000/health || exit 1

CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
