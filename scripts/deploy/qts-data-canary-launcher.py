#!/usr/bin/env python3
"""QTS 数据源金丝雀 launchd 启动器（4-5，2026-12-19，源文件入库版）。

部署副本：~/.local/bin/qts-data-canary-launcher.py（内置盘）
源文件  ：QTS scripts/deploy/qts-data-canary-launcher.py（版本控制）
改动源文件后必须重跑 scripts/deploy/install-qts-data-canary.sh 同步。

行为：
  - 从 QTS 根 `.env` 只读白名单键（DATABASE_URL / CANARY_DATABASE_URL /
    FEISHU_WEBHOOK）注入子进程环境，**不记录任何值**；
  - 以当前（已授权的）Python 拉起 scripts/canary_data_sources.py，脚本内部
    再为每个探针起独立子进程 + 硬超时；本启动器外层另加 120s 兜底超时；
  - 透传子进程退出码（源挂 → 非零），日志写 ~/.agent-autoloop/logs/
    qts-data-canary.log（超过 2 MiB 轮转一份 .log.1）。
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

REPO_ROOT = Path(
    os.environ.get("QTS_REPO_ROOT") or Path.home() / "WorkBuddy" / "QuantTradingSystem"
).expanduser()
SCRIPT = REPO_ROOT / "scripts" / "canary_data_sources.py"
ENV_FILE = REPO_ROOT / ".env"
ENV_KEYS = ("DATABASE_URL", "CANARY_DATABASE_URL", "FEISHU_WEBHOOK")
OUTER_TIMEOUT_SECONDS = 120

LOG_DIR = Path.home() / ".agent-autoloop" / "logs"
_LOG_MAX_BYTES = 2 * 1024 * 1024
_LOG_FILE = LOG_DIR / "qts-data-canary.log"
_CRED_RE = re.compile(r"://[^@\s/]+@")


def _sanitize(text: object) -> str:
    return _CRED_RE.sub("://***@", str(text))


def log(msg: str) -> None:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    try:
        if _LOG_FILE.exists() and _LOG_FILE.stat().st_size > _LOG_MAX_BYTES:
            _LOG_FILE.replace(_LOG_FILE.with_suffix(".log.1"))
    except OSError:
        pass  # 轮转失败不影响本次写入
    with _LOG_FILE.open("a", encoding="utf-8") as f:
        f.write(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] {_sanitize(msg)}\n")


def load_env_file(path: Path, keys: tuple[str, ...] = ENV_KEYS) -> dict[str, str]:
    """解析 .env 并只返回白名单键的非空值（支持 `export K=V` 与成对引号）。"""
    if not path.exists():
        return {}
    out: dict[str, str] = {}
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return {}
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, _, raw = stripped.partition("=")
        key = key.strip()
        if key.startswith("export "):
            key = key[len("export ") :].strip()
        if key not in keys:
            continue
        raw = raw.strip()
        if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in "\"'":
            raw = raw[1:-1]
        if raw:
            out[key] = raw
    return out


def main() -> int:
    if not SCRIPT.exists():
        log(f"⚠️ 探针脚本不存在：{SCRIPT}（QTS_REPO_ROOT={REPO_ROOT}）")
        return 1

    env = dict(os.environ)
    env["PATH"] = "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
    env.update(load_env_file(ENV_FILE))
    if not env.get("DATABASE_URL") and not env.get("CANARY_DATABASE_URL"):
        log("⚠️ .env 未提供 DATABASE_URL / CANARY_DATABASE_URL，db 探针将以 fail 告终")

    cmd = [sys.executable, str(SCRIPT), *sys.argv[1:]]
    log(f"开始数据源金丝雀：{' '.join(cmd[1:]) or '(默认参数)'}")
    try:
        proc = subprocess.run(
            cmd,
            env=env,
            capture_output=True,
            text=True,
            timeout=OUTER_TIMEOUT_SECONDS,
        )
    except subprocess.TimeoutExpired:
        log(f"⚠️ 金丝雀外层超时（{OUTER_TIMEOUT_SECONDS}s），判失败")
        return 1
    except OSError as exc:
        log(f"⚠️ 金丝雀启动失败 {type(exc).__name__}: {exc}")
        return 1
    for stream, name in ((proc.stdout, "stdout"), (proc.stderr, "stderr")):
        body = (stream or "").strip()
        if body:
            log(f"{name}: {body[-500:]}")
    log(f"金丝雀退出码={proc.returncode}")
    return proc.returncode


if __name__ == "__main__":
    sys.exit(main())
