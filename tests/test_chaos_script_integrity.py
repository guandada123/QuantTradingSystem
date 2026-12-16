"""混沌测试脚本结构完整性回归测试（不依赖 Docker）。"""

import ast
from collections import Counter
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "chaos_test.py"


def _parse():
    return ast.parse(SCRIPT.read_text(encoding="utf-8"))


def test_no_duplicate_top_level_definitions():
    """顶层函数/类名不得重复定义（防止尾部追加覆盖或死代码再次出现）。"""
    tree = _parse()
    names = [
        n.name
        for n in tree.body
        if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef)
    ]
    duplicates = [name for name, count in Counter(names).items() if count > 1]
    assert duplicates == [], f"重复定义: {duplicates}"


def test_main_guard_is_last_statement():
    """__main__ 入口必须位于文件末尾，避免后续顶层定义在脚本运行时不可见。"""
    tree = _parse()
    assert tree.body, "脚本不应为空"
    last = tree.body[-1]
    assert isinstance(last, ast.If), f"最后一条语句应为入口判断，实际为 {type(last).__name__}"
    test = last.test
    assert isinstance(test, ast.Compare)
    assert isinstance(test.left, ast.Name) and test.left.id == "__name__"
