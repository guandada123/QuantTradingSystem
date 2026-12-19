"""2-1：脚本 sync_requirements_lock.py 的服务 pin 一致性校验回归测试（不联网）。"""

from __future__ import annotations

import importlib.util
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]


def _load():
    spec = importlib.util.spec_from_file_location(
        "sync_requirements_lock", REPO / "scripts" / "sync_requirements_lock.py"
    )
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def _write_fixture(root: Path) -> None:
    (root / "strategy-service").mkdir(parents=True)
    (root / "execution-service").mkdir(parents=True)
    (root / "ai-scheduler").mkdir(parents=True)
    (root / "pyproject.toml").write_text(
        """
[project]
name = "demo"

[project.optional-dependencies]
strategy = ["fastapi>=0.115.0,<1.0", "sqlalchemy[asyncio]>=2.0.36,<3.0"]
execution = ["fastapi>=0.115.0", "greenlet>=3.0"]
ai-scheduler = ["fastapi>=0.115.0"]
shared = ["pydantic>=2.10.0,<3.0"]
""",
        encoding="utf-8",
    )
    (root / "uv.lock").write_text(
        """
version = 1

[[package]]
name = "fastapi"
version = "0.150.0"

[[package]]
name = "sqlalchemy"
version = "2.0.50"

[[package]]
name = "pydantic"
version = "2.13.0"

[[package]]
name = "greenlet"
version = "3.5.3"
""",
        encoding="utf-8",
    )
    (root / "strategy-service" / "requirements.pinned.txt").write_text(
        "# header\nfastapi==0.162.0\nSQLAlchemy[asyncio]==2.1.8\npydantic==2.14.0\n",
        encoding="utf-8",
    )
    (root / "execution-service" / "constraints.txt").write_text(
        "fastapi==0.162.0\ngreenlet==3.5.3\npydantic==2.14.0\n",
        encoding="utf-8",
    )
    (root / "ai-scheduler" / "constraints.txt").write_text(
        "fastapi==0.162.0\npydantic==2.14.0\n",
        encoding="utf-8",
    )


def test_service_pins_clean_fixture_passes(tmp_path):
    mod = _load()
    _write_fixture(tmp_path)
    assert mod.service_pin_problems(tmp_path) == []


def test_cross_service_conflict_detected(tmp_path):
    mod = _load()
    _write_fixture(tmp_path)
    p = tmp_path / "ai-scheduler" / "constraints.txt"
    p.write_text(p.read_text(encoding="utf-8").replace("fastapi==0.162.0", "fastapi==0.161.0"))
    problems = mod.service_pin_problems(tmp_path)
    assert any("跨服务版本不一致：fastapi" in item for item in problems), problems


def test_pin_older_than_uv_lock_detected(tmp_path):
    mod = _load()
    _write_fixture(tmp_path)
    p = tmp_path / "execution-service" / "constraints.txt"
    p.write_text(p.read_text(encoding="utf-8").replace("greenlet==3.5.3", "greenlet==3.5.2"))
    problems = mod.service_pin_problems(tmp_path)
    assert any("greenlet==3.5.2 落后于 uv.lock（3.5.3）" in item for item in problems), problems


def test_pyproject_constraint_violation_detected(tmp_path):
    mod = _load()
    _write_fixture(tmp_path)
    p = tmp_path / "strategy-service" / "requirements.pinned.txt"
    p.write_text(p.read_text(encoding="utf-8").replace("==2.1.8", "==3.0.0"))
    problems = mod.service_pin_problems(tmp_path)
    assert any("sqlalchemy==3.0.0 不满足 pyproject 约束 >=2.0.36" in item for item in problems), (
        problems
    )


def test_malformed_and_duplicate_lines_reported(tmp_path):
    mod = _load()
    _write_fixture(tmp_path)
    p = tmp_path / "execution-service" / "constraints.txt"
    p.write_text(
        p.read_text(encoding="utf-8") + "not a requirement line\nfastapi==0.160.0\n",
        encoding="utf-8",
    )
    problems = mod.service_pin_problems(tmp_path)
    assert any("格式非法" in item for item in problems), problems
    assert any("同名冲突" in item for item in problems), problems


def test_satisfies_helpers():
    mod = _load()
    assert mod._satisfies("2.1.8", ">=2.0.36,<3.0")
    assert not mod._satisfies("3.0.0", ">=2.0.36,<3.0")
    assert mod._satisfies("0.4.71b0", ">=0.3.14b")
    assert mod._satisfies("1.4.5", "~=1.4.0")
    assert not mod._satisfies("1.5.0", "~=1.4.0")
    assert mod._satisfies("2.14.0", "==2.14.0")
    assert not mod._satisfies("2.14.1", "==2.14.0")


def test_repo_pins_are_consistent():
    mod = _load()
    assert mod.service_pin_problems(REPO) == []
