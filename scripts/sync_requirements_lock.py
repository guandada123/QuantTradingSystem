#!/usr/bin/env python3
"""从 uv.lock 派生 requirements.lock，并提供一致性校验。

## 为什么需要（2026-10-24）

本仓有**两个锁文件**：
  · `uv.lock`            —— 真相源（uv 解析的完整图，含 marker/hash；本脚本用 tomllib 直读）
  · `requirements.lock`  —— 派生视图（pip freeze 风格 `name==version`，无 marker）
CI 的 `lock-audit` 两个都扫。于是两个文件必须同步，但**此前没有任何工具维护派生文件**：
它是手工生成的一次性产物，改依赖时只改 uv.lock → 派生文件留在旧版本 →
lock-audit 持续报"已修复的漏洞"（实测 2026-10-24：uv.lock 已升 aiohttp 3.14.5，
requirements.lock 仍是 3.14.3，CI 照旧判红）。

这正是「依赖清单多真源」的典型后果：**门禁读的是哪一份，决定了它是假绿还是假红。**

## 用法

    python3 scripts/sync_requirements_lock.py            # 重写 requirements.lock
    python3 scripts/sync_requirements_lock.py --check    # 只校验，不一致则 exit 1

`--check` 适合放进 CI / pre-commit：改依赖时忘了同步，会当场失败而不是等 audit 报红。

## 2026-12-19（2-1）：`--check` 扩到三个服务 pin 文件（Q8 单一真源）

单一真源分工（Q8，不强行合并两套版本）：
  · 服务级 pin（`strategy-service/requirements.pinned.txt`、`execution-service/constraints.txt`、
    `ai-scheduler/constraints.txt`）—— **镜像构建真源**（Dockerfile 的 `-r` / `-c` 输入）；
  · 根 `uv.lock` / `requirements.lock` —— **开发/CI/审计真源**；
  · CI `lock-audit` 同时审计三者（S2，`scripts/audit_service_pins.py`）。

`--check` 在原有 `requirements.lock ↔ uv.lock` 校验之外，再校验三个服务 pin 文件：
  1. 格式合法（`name[extras]==version`）且无同名冲突；
  2. **跨服务一致**：同一包在多个服务 pin 中版本必须相同（防止只升一个服务）；
  3. **不得落后于 uv.lock**：共同包的服务 pin 版本不得低于根锁（防止只升根锁、镜像落后）；
  4. 满足 `pyproject.toml` 对应 extras（+`shared`）的版本约束。

## 格式约定（刻意保守）

保留派生文件的既有格式，不引入 uv export 的 marker：
  · 两行头注（含包数）
  · `name==version`，按包名排序
  · 保留根项目自身那一行（`--no-emit-project` 会把它排除，需单独补回）
去掉 marker 是有意的：CI 的 audit 脚本按 `name==version` 解析，marker 会让它漏包或报错。
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOCK = ROOT / "requirements.lock"
HEADER = "# Synced from uv.lock (uv-lock -> pinned requirements)"
_NAME_VER = re.compile(r"^([A-Za-z0-9_.\-]+)==([^\s;]+)")
_PIN_LINE = re.compile(r"^([A-Za-z0-9_.\-]+)(\[[A-Za-z0-9_,.\-]+\])?\s*==\s*([^\s;#]+)$")
_NORM_RE = re.compile(r"[-_.]+")

# Q8：服务 pin 文件是镜像构建真源；service → (文件, pyproject extras 含 shared)
SERVICE_PIN_FILES: dict[str, str] = {
    "strategy": "strategy-service/requirements.pinned.txt",
    "execution": "execution-service/constraints.txt",
    "ai-scheduler": "ai-scheduler/constraints.txt",
}
SERVICE_EXTRAS: dict[str, tuple[str, ...]] = {
    "strategy": ("strategy", "shared"),
    "execution": ("execution", "shared"),
    "ai-scheduler": ("ai-scheduler", "shared"),
}


def _norm(name: str) -> str:
    return _NORM_RE.sub("-", name).lower()


def _uv_export(root: Path = ROOT) -> dict[str, str]:
    """uv.lock → {包名小写: 版本}。

    直接用 tomllib 读 uv.lock，**不调用 uv 可执行文件** ——
    CI 的 lock-audit job 只装了 Python，没有 uv（2026-10-24 实测：
    用 `uv export` 的版本在 CI 里报 FileNotFoundError: 'uv'）。
    而 uv.lock 本身就是 TOML，直读零依赖、结果与 `uv export` 等价
    （实测 189 包、无重名，根项目行也天然在内，无需额外补回）。
    """
    import tomllib

    data = tomllib.loads((root / "uv.lock").read_text(encoding="utf-8"))
    out: dict[str, str] = {}
    for pkg in data.get("package", []):
        name, ver = pkg.get("name"), pkg.get("version")
        if name and ver:
            out[str(name).lower()] = str(ver)
    return out


def _parse_lock(root: Path = ROOT) -> dict[str, str]:
    out: dict[str, str] = {}
    lock = root / "requirements.lock"
    for line in lock.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        m = _NAME_VER.match(line)
        if m:
            out[m.group(1).lower()] = m.group(2)
    return out


def _project_row() -> str:
    """根项目自身那一行（形如 `quant-trading-system==0.2.0`）。

    `uv export --no-emit-project` 会跳过它，但派生文件历史上含这一行
    （别处可能按它做版本断言），保留以维持格式稳定。
    """
    for line in LOCK.read_text(encoding="utf-8").splitlines():
        m = _NAME_VER.match(line.strip())
        if m and m.group(1).lower().replace("_", "-") == "quant-trading-system":
            return f"{m.group(1)}=={m.group(2)}"
    return ""


def drift(root: Path = ROOT) -> dict[str, tuple[str | None, str | None]]:
    cur, want = _parse_lock(root), _uv_export(root)
    return {k: (cur.get(k), want.get(k)) for k in set(cur) | set(want) if cur.get(k) != want.get(k)}


def _version_key(version: str) -> tuple[tuple[int, ...], int, str]:
    """宽松版本号比较键：数字段去尾零；预发布后缀（b0/rc1 等）小于正式版。"""
    m = re.match(r"^(\d+(?:\.\d+)*)(.*)$", version.strip())
    if not m:
        return ((0,), 0, version)
    nums = [int(x) for x in m.group(1).split(".")]
    while len(nums) > 1 and nums[-1] == 0:
        nums.pop()
    suffix = m.group(2)
    return (tuple(nums), 1 if not suffix else 0, suffix)


def _satisfies(version: str, clauses: str) -> bool:
    """检查 version 是否满足形如 `>=2.10.0,<3.0` 的约束串（支持 >= <= == != > < ~=）。"""
    vk = _version_key(version)
    for raw in clauses.split(","):
        clause = raw.strip()
        if not clause:
            continue
        m = re.match(r"^(>=|<=|==|!=|>|<|~=)\s*(\S+)$", clause)
        if not m:
            continue  # 非法/不认识的约束不在这里判，交给 pip 解析
        op, target = m.group(1), m.group(2)
        tk = _version_key(target)
        if op == ">=" and not vk >= tk:
            return False
        if op == "<=" and not vk <= tk:
            return False
        if op == ">" and not vk > tk:
            return False
        if op == "<" and not vk < tk:
            return False
        if op == "==" and vk[:2] != tk[:2]:
            return False
        if op == "!=" and vk[:2] == tk[:2]:
            return False
        if op == "~=":
            # 兼容版本：>=target 且同前缀（少最后一段的 == 前缀匹配）
            nums = target.split(".")
            prefix = ".".join(nums[:-1]) if len(nums) > 1 else target
            if not vk >= tk:
                return False
            prefix_key = _version_key(prefix + ".0")
            if vk[0][: len(prefix_key[0])] != prefix_key[0]:
                return False
    return True


def parse_service_pin(path: Path) -> tuple[dict[str, str], list[str]]:
    """解析一个服务 pin 文件 → ({归一化包名: 版本}, 问题列表)。"""
    pins: dict[str, str] = {}
    problems: list[str] = []
    for lineno, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        line = line.split(" #", 1)[0].strip()
        m = _PIN_LINE.match(line)
        if not m:
            problems.append(
                f"{path.name}:{lineno} 格式非法（应为 name[extras]==version）：{raw.strip()!r}"
            )
            continue
        key = _norm(m.group(1))
        ver = m.group(3)
        if key in pins and pins[key] != ver:
            problems.append(f"{path.name}:{lineno} 同名冲突：{key} 同时为 {pins[key]} 与 {ver}")
            continue
        pins[key] = ver
    return pins, problems


def _pyproject_specifiers(root: Path, extras: tuple[str, ...]) -> dict[str, list[str]]:
    import tomllib

    data = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
    opt = data.get("project", {}).get("optional-dependencies", {})
    out: dict[str, list[str]] = {}
    for extra in extras:
        for req in opt.get(extra, []):
            body = req.split(";", 1)[0].strip()
            m = re.match(r"^([A-Za-z0-9_.\-]+)(\[[^\]]+\])?\s*(.*)$", body)
            if not m or not m.group(3):
                continue
            out.setdefault(_norm(m.group(1)), []).append(m.group(3).strip())
    return out


def service_pin_problems(root: Path = ROOT) -> list[str]:
    """校验三个服务 pin 文件：格式/重复、跨服务一致、不落后根锁、满足 pyproject 约束。"""
    problems: list[str] = []
    parsed: dict[str, dict[str, str]] = {}
    for service, rel in SERVICE_PIN_FILES.items():
        path = root / rel
        if not path.exists():
            problems.append(f"缺少服务 pin 文件：{rel}")
            continue
        pins, file_problems = parse_service_pin(path)
        parsed[service] = pins
        problems.extend(file_problems)

    # 跨服务一致
    names = set().union(*[set(p) for p in parsed.values()]) if parsed else set()
    for name in sorted(names):
        versions = {s: p[name] for s, p in parsed.items() if name in p}
        if len(set(versions.values())) > 1:
            detail = ", ".join(f"{s}={v}" for s, v in sorted(versions.items()))
            problems.append(f"跨服务版本不一致：{name}（{detail}）")

    # 不得落后于 uv.lock
    uv = _uv_export(root)
    for service, pins in parsed.items():
        for name, ver in sorted(pins.items()):
            root_ver = uv.get(name)
            if root_ver and _version_key(ver) < _version_key(root_ver):
                problems.append(
                    f"{service} 的 {name}=={ver} 落后于 uv.lock（{root_ver}）：需同步升级服务 pin 或重建镜像"
                )

    # 满足 pyproject extras 版本约束
    for service, pins in parsed.items():
        specs = _pyproject_specifiers(root, SERVICE_EXTRAS[service])
        for name, clauses_list in sorted(specs.items()):
            if name not in pins:
                continue
            for clauses in clauses_list:
                if not _satisfies(pins[name], clauses):
                    problems.append(
                        f"{service} 的 {name}=={pins[name]} 不满足 pyproject 约束 {clauses}"
                    )
    return problems


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="只校验，不一致 exit 1")
    args = ap.parse_args()

    d = drift()
    # 根项目行是派生视图特有的一行，不算漂移
    d.pop("quant-trading-system", None)

    if args.check:
        if d:
            print(f"FAIL 派生锁文件与 uv.lock 有 {len(d)} 处不一致：", file=sys.stderr)
            for k, (a, b) in sorted(d.items()):
                print(f"  {k:28} 现行={a or '(缺)':14} uv.lock={b or '(缺)'}", file=sys.stderr)
            print("修法：python3 scripts/sync_requirements_lock.py", file=sys.stderr)
            return 1
        pin_problems = service_pin_problems()
        if pin_problems:
            print(f"FAIL 服务 pin 文件校验有 {len(pin_problems)} 处问题：", file=sys.stderr)
            for item in pin_problems:
                print(f"  - {item}", file=sys.stderr)
            print(
                "修法：更新对应服务 pin 文件（对齐跨服务版本 / 满足 pyproject 约束 / 不落后 uv.lock）",
                file=sys.stderr,
            )
            return 1
        counts = []
        for service, rel in SERVICE_PIN_FILES.items():
            pins, _ = parse_service_pin(ROOT / rel)
            counts.append(f"{service} {len(pins)}")
        print(
            f"OK requirements.lock 与 uv.lock 一致（{len(_parse_lock())} 包）；"
            f"服务 pin 校验通过（{' / '.join(counts)}）"
        )
        return 0

    if not d:
        print(f"无需改动（{len(_parse_lock())} 包已一致）")
        return 0

    want = _uv_export()
    proj = _project_row()
    if proj:
        want["quant-trading-system"] = proj.split("==", 1)[1]

    lines = [HEADER, f"# synced packages: {len(want)}"]
    lines += [f"{name}=={ver}" for name, ver in sorted(want.items())]
    LOCK.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"已重写 requirements.lock：{len(want)} 包（原 {len(_parse_lock())}）")
    for k, (a, b) in sorted(d.items()):
        print(f"  {k:28} {a or '(缺)':14} → {b or '(缺)'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
