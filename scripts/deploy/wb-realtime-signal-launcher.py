#!/usr/bin/env python3
"""QTS 实时信号管线 launchd 启动器（2026-12-13 恢复调度，源文件入库版）。

launchd 直接起 bash/python 读外置工作卷可能被 TCC 拒绝（EPERM）
（stat 能过 = 假绿灯，实际 open 失败）。本启动器用**已授权**的
~/.workbuddy/binaries python 运行，再派生子进程执行业务脚本——
子进程继承父进程 TCC 授权（与 claw-script-runner.py / lark-cli-sync 同款模式）。

由 realtime_pipeline.sh 内部再派生任意工具读 /tmp/claw_data 等外置卷路径，
继承链成立，不再复现 P0-3 的「静默空报告」。

运行位置：~/.local/bin/wb-realtime-signal-launcher.py（内置盘部署副本）
源文件  ：QTS scripts/deploy/wb-realtime-signal-launcher.py（版本控制）
改动源文件后必须重跑 scripts/deploy/install-wb-realtime-signal.sh 同步，
否则改了不生效（软链 SSD 掉线时 launchd 会 ENOENT 静默停摆）。
"""

from __future__ import annotations

import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

# launchd 由 plist 显式指定已授权的 Python。允许隔离实例指定同级仓路径。
CLAW = Path(os.environ.get("QTS_CLAW_ROOT") or Path.home() / "WorkBuddy" / "Claw").expanduser()
LOG_DIR = Path.home() / ".agent-autoloop" / "logs"
PIPE = CLAW / ".workbuddy" / "scripts" / "realtime_pipeline.sh"
IS_TRADING = CLAW / ".workbuddy" / "scripts" / "is_trading_day.py"

# 日志轮转：超过 2 MiB 时保留一份 .1 备份，防单文件无限膨胀（2026-12-13 M4）
_LOG_MAX_BYTES = 2 * 1024 * 1024
_LOG_FILE = LOG_DIR / "wb-realtime-signal.log"


def log(msg: str) -> None:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    try:
        if _LOG_FILE.exists() and _LOG_FILE.stat().st_size > _LOG_MAX_BYTES:
            _LOG_FILE.replace(_LOG_FILE.with_suffix(".log.1"))
    except OSError:
        pass  # 轮转失败不影响本次写入
    with _LOG_FILE.open("a", encoding="utf-8") as f:
        f.write(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] {msg}\n")


def main() -> int:
    # 交易日判据：退出码 0=交易日 / 1=非交易日 / 2=日历异常（fail-closed）
    try:
        r = subprocess.run(
            [str(IS_TRADING)],
            capture_output=True,
            text=True,
            timeout=60,
        )
    except (subprocess.TimeoutExpired, OSError) as exc:
        log(f"⚠️ is_trading_day 执行失败 {type(exc).__name__}: {exc}，fail-closed 跳过")
        return 1
    # rc=1 必须同时带「非交易日」输出才算休市；脚本崩溃（traceback）同样 rc=1，须与休市区分
    if r.returncode == 1 and "非交易日" in r.stdout:
        log(f"非交易日，跳过（is_trading_day rc=1：{r.stdout.strip()}）")
        return 0
    if r.returncode == 2:
        log("⚠️ 交易日日历异常（rc=2），fail-closed 跳过本轮，不误跑")
        return 1
    if r.returncode != 0:
        tail = (r.stderr or r.stdout).strip()[-300:]
        log(f"⚠️ is_trading_day 意外退出码 rc={r.returncode}，fail-closed 跳过：{tail}")
        return 1

    log("交易日，开始实时信号管线（无参分支，不推群）")

    # 显式 PATH：launchd 环境不继承交互 shell，docker 在 /opt/homebrew/bin；
    # 授权 python 派生 bash → bash 内再派生工具，继承链保持 TCC 授权。
    env = dict(os.environ)
    env["PATH"] = "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"

    # 注意：不传 --auto / --stocks。无参分支让容器内 build_stock_list 全量读取
    # portfolio + watchlist，claw_sources 双路均可观测；--auto 会把自动取票转成
    # --stocks，而 live_pipeline 的 read_watchlist=not args.stocks 会让 watchlist
    # 侧变 not_read，观测口径丢失半边（2026-12-13 实测确认，勿回退）。
    try:
        p = subprocess.run(
            ["/bin/bash", str(PIPE)],
            env=env,
            timeout=900,
        )
    except (subprocess.TimeoutExpired, OSError) as exc:
        log(f"⚠️ 管线执行失败 {type(exc).__name__}: {exc}")
        return 1
    log(f"管线退出码={p.returncode}")
    return p.returncode


if __name__ == "__main__":
    sys.exit(main())
