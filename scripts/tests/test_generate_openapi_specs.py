"""generate_openapi_specs 回归测试：失败必须返回非零退出码，不得打印完成假成功。"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from urllib.error import URLError

MODULE_PATH = Path(__file__).resolve().parents[1] / "generate_openapi_specs.py"
spec = importlib.util.spec_from_file_location("generate_openapi_specs", MODULE_PATH)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

SERVICE_FILES = (
    "strategy-service.json",
    "execution-service.json",
    "ai-scheduler.json",
)


def test_generate_specs_all_success_returns_zero(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(mod, "fetch_openapi", lambda port, host: {"paths": {"/a": {}, "/b": {}}})
    rc = mod.generate_specs(output_dir=str(tmp_path), host="http://example.invalid")
    assert rc == 0
    for name in SERVICE_FILES:
        assert (tmp_path / name).exists()
    out = capsys.readouterr().out
    assert "生成完成" in out
    assert "2 个端点" in out


def test_generate_specs_partial_failure_returns_failed_count(tmp_path, monkeypatch, capsys):
    calls = {"n": 0}

    def fake_fetch(port, host):
        calls["n"] += 1
        if calls["n"] == 1:
            raise URLError("connection refused")
        return {"paths": {"/ok": {}}}

    monkeypatch.setattr(mod, "fetch_openapi", fake_fetch)
    rc = mod.generate_specs(output_dir=str(tmp_path))
    assert rc == 1
    out = capsys.readouterr().out
    assert "未完成" in out
    assert "1/3" in out
    assert "strategy-service(:8000)" in out
    assert not (tmp_path / SERVICE_FILES[0]).exists()
    assert (tmp_path / SERVICE_FILES[1]).exists()


def test_generate_specs_all_failed_returns_three(tmp_path, monkeypatch, capsys):
    def fake_fetch(port, host):
        raise RuntimeError("boom")

    monkeypatch.setattr(mod, "fetch_openapi", fake_fetch)
    rc = mod.generate_specs(output_dir=str(tmp_path))
    assert rc == 3
    out = capsys.readouterr().out
    assert "未完成" in out
    assert "生成完成" not in out
    assert not any((tmp_path / name).exists() for name in SERVICE_FILES)
