"""Guard: every direct ``akshare`` attribute call in production code must exist.

2026-12-19: akshare 1.20.81 removed ``stock_zh_index_spot_em`` /
``stock_zh_index_daily`` / ``stock_zh_a_hist`` (renamed to index_zh_* /
stock_zh_a_hist_em) and ``stock_financial_abstract_ths`` was removed earlier.
Unit tests mocked ``akshare`` so the renames went undetected until runtime.
This guard scans production sources via AST and checks the installed module.
"""

from __future__ import annotations

import ast
from pathlib import Path
from types import SimpleNamespace

# Guarded compatibility fallback for environments with akshare < 1.20.41:
# ``_fetch_roe`` only calls it when ``stock_financial_key_indicator_ths`` absent.
_ALLOWED_LEGACY_ATTRS = {"stock_financial_abstract_ths"}

_REPO_ROOT = Path(__file__).resolve().parents[2]
_SCAN_DIRS = ("strategy-service", "shared")
_SKIP_PARTS = {".venv", "venv", "__pycache__", "tests"}


def _collect_akshare_attrs(source: str) -> list[tuple[str, int]]:
    """Return (attribute, lineno) for direct calls on an akshare alias."""
    tree = ast.parse(source)
    aliases: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == "akshare":
                    aliases.add(alias.asname or alias.name)
    if not aliases:
        return []
    usages: list[tuple[str, int]] = []
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and isinstance(node.func.value, ast.Name)
            and node.func.value.id in aliases
        ):
            usages.append((node.func.attr, node.lineno))
    return usages


def _missing_attrs(attrs: set[str], module: object) -> set[str]:
    """Return attrs not present on module (pure, testable)."""
    return {name for name in attrs if not hasattr(module, name)}


def _iter_production_sources() -> list[Path]:
    files: list[Path] = []
    for dirname in _SCAN_DIRS:
        base = _REPO_ROOT / dirname
        for path in sorted(base.rglob("*.py")):
            if _SKIP_PARTS.intersection(path.parts):
                continue
            files.append(path)
    return files


def test_all_direct_akshare_calls_exist_in_installed_version() -> None:
    """Every production ``ak.<fn>()`` (except guarded legacy fallback) exists."""
    import akshare

    referenced: set[str] = set()
    missing: dict[str, list[str]] = {}
    for path in _iter_production_sources():
        source = path.read_text(encoding="utf-8")
        for attr, lineno in _collect_akshare_attrs(source):
            referenced.add(attr)
            if attr in _ALLOWED_LEGACY_ATTRS:
                continue
            if not hasattr(akshare, attr):
                rel = path.relative_to(_REPO_ROOT)
                missing.setdefault(attr, []).append(f"{rel}:{lineno}")

    assert referenced, "未扫描到任何 akshare 直接调用，检查扫描路径是否失效"
    assert not missing, f"akshare 已无这些函数: {missing}（安装版本 {akshare.__version__}）"


def test_collector_detects_alias_call_and_ignores_comments() -> None:
    source = (
        'import akshare as ak\n# ak.removed_fn()\nx = ak.index_zh_daily_sina(symbol="sh000001")\n'
    )
    assert _collect_akshare_attrs(source) == [("index_zh_daily_sina", 3)]


def test_missing_attr_detection_flags_unknown_function() -> None:
    fake_module = SimpleNamespace(existing_fn=lambda: None)
    missing = _missing_attrs({"existing_fn", "removed_fn"}, fake_module)
    assert missing == {"removed_fn"}
