#!/usr/bin/env python3
"""过滤 pip freeze 输出，供 pip-audit 使用（S2，2026-12-18）。

原因：`pip freeze` 含本仓自身 editable/本地来源行（如
`quanttradingsystem @ file:///home/runner/work/...` 或 `-e git+...`），
pip-audit 无法解析这些非 PyPI 需求 → 整个审计报错退出（报告虽写出但为空壳）。
只剔除「本地/可编辑/非 PyPI 来源」行，保留所有 `name==version` 行。
"""

from __future__ import annotations

import sys


def filter_frozen_lines(text: str) -> list[str]:
    kept: list[str] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith(("#", "-e ", "git+")):
            continue
        if " @ " in line and ("file://" in line or "git+" in line or "hg+" in line):
            continue
        kept.append(line)
    return kept


def main() -> int:
    filtered = filter_frozen_lines(sys.stdin.read())
    sys.stdout.write("\n".join(filtered) + ("\n" if filtered else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
