#!/usr/bin/env python3
"""按固定版本 audit_locks.py 审计三服务 pin 文件（S2，2026-12-18）。

为什么需要本脚本：EAK v8 `audit_locks.py` 只发现 `uv.lock` / `requirements.lock`，
不支持自定义锁文件名；而本仓三个服务的 pin 文件
（strategy-service/requirements.pinned.txt、execution-service/constraints.txt、
ai-scheduler/constraints.txt）是镜像构建的真源，必须与根锁使用**同一判据**审计。

做法：逐个复制到临时目录并改名为 `requirements.lock`，连同豁免表一起交给
`audit_locks.py --root <tmp> --allowlist .github/lock_audit_allowlist.json`。
退出码沿用审计脚本语义：0 通过；1 有可处置漏洞；2 无法判定（OSV/解析失败）。
多个文件取最大退出码，任一失败即整体失败（fail-closed）。
"""

from __future__ import annotations

import argparse
import subprocess
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_TARGETS = (
    "strategy-service/requirements.pinned.txt",
    "execution-service/constraints.txt",
    "ai-scheduler/constraints.txt",
)
DEFAULT_ALLOWLIST = ".github/lock_audit_allowlist.json"
TEMP_ALLOWLIST_REL = ".github/lock_audit_allowlist.json"


def audit_target(
    target: Path,
    audit_script: Path,
    allowlist: Path,
    *,
    python: str = sys.executable,
) -> int:
    """把单个 pin 文件当作 requirements.lock 审计，返回 audit_locks.py 的退出码。"""
    with tempfile.TemporaryDirectory(prefix="qts-pin-audit-") as tmp:
        root = Path(tmp)
        (root / "requirements.lock").write_bytes(target.read_bytes())
        dest_allowlist = root / TEMP_ALLOWLIST_REL
        dest_allowlist.parent.mkdir(parents=True, exist_ok=True)
        dest_allowlist.write_bytes(allowlist.read_bytes())

        proc = subprocess.run(
            [
                python,
                str(audit_script),
                "--root",
                str(root),
                "--allowlist",
                TEMP_ALLOWLIST_REL,
            ],
            capture_output=True,
            text=True,
        )
    print(f"── audit {target.name} (as requirements.lock) ──")
    if proc.stdout.strip():
        print(proc.stdout.rstrip())
    if proc.stderr.strip():
        print(proc.stderr.rstrip(), file=sys.stderr)
    return proc.returncode


def audit_all(
    targets: list[str],
    audit_script: Path,
    allowlist: Path,
    *,
    repo_root: Path = REPO_ROOT,
) -> int:
    overall = 0
    for rel in targets:
        target = repo_root / rel
        if not target.is_file():
            print(f"🔴 缺少 pin 文件: {rel}", file=sys.stderr)
            overall = max(overall, 2)
            continue
        rc = audit_target(target, audit_script, allowlist)
        if rc != 0:
            print(f"🔴 {rel}: audit_locks.py 退出码 {rc}", file=sys.stderr)
        overall = max(overall, rc)
    print(
        f"\n服务 pin 审计合计: {len(targets)} 个文件，结果退出码 {overall} "
        f"（0=通过, 1=有可处置漏洞, 2=无法判定）"
    )
    return overall


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="审计三服务 pin 文件的依赖漏洞")
    parser.add_argument(
        "--audit-script",
        type=Path,
        default=Path("/tmp/audit_locks.py"),
        help="EAK audit_locks.py 路径（CI 拉取固定版本到 /tmp）",
    )
    parser.add_argument(
        "--allowlist",
        type=Path,
        default=REPO_ROOT / DEFAULT_ALLOWLIST,
        help="豁免表路径（复制进临时根目录后随审计脚本一起读取）",
    )
    parser.add_argument(
        "targets",
        nargs="*",
        default=list(DEFAULT_TARGETS),
        help="待审计 pin 文件（相对仓库根），默认三个服务 pin 文件",
    )
    args = parser.parse_args(argv)
    audit_script = (
        args.audit_script if args.audit_script.is_absolute() else Path.cwd() / args.audit_script
    )
    allowlist = args.allowlist
    if not allowlist.is_absolute():
        allowlist = Path.cwd() / allowlist
    if not audit_script.is_file():
        print(f"🔴 审计脚本不存在: {audit_script}", file=sys.stderr)
        return 2
    if not allowlist.is_file():
        print(f"🔴 豁免表不存在: {allowlist}", file=sys.stderr)
        return 2
    return audit_all(args.targets, audit_script, allowlist)


if __name__ == "__main__":
    sys.exit(main())
