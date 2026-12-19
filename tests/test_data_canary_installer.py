"""数据源金丝雀调度链验收测试（4-5）。

- 安装器 acceptance：复制输入到临时目录 + 临时 HOME，校验双源通过才更新部署副本，
  且绝不调用 launchctl；
- 启动器：只从 .env 读取白名单键、不记录凭据值、透传探针退出码。
"""

from __future__ import annotations

import importlib.util
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
DEPLOY = REPO / "scripts/deploy"
LAUNCHER = "qts-data-canary-launcher.py"
PLIST = "com.user.qts-data-canary.plist"
INSTALLER = "install-qts-data-canary.sh"


def _load_launcher():
    spec = importlib.util.spec_from_file_location("qts_data_canary_launcher", DEPLOY / LAUNCHER)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


@pytest.mark.skipif(sys.platform != "darwin", reason="installer uses macOS plutil")
@pytest.mark.parametrize("broken", [None, LAUNCHER, PLIST])
def test_validate_both_before_install(tmp_path, broken):
    src = tmp_path / "source"
    shutil.copytree(DEPLOY, src)
    home = tmp_path / "home"
    targets = {
        LAUNCHER: home / ".local/bin" / LAUNCHER,
        PLIST: home / "Library/LaunchAgents" / PLIST,
    }
    for target in targets.values():
        target.parent.mkdir(parents=True)
        target.write_bytes(b"old copy")
    if broken:
        (src / broken).write_text("<broken\n")
    # Guard against inadvertently starting a real launchd job.
    guard = tmp_path / "launchctl"
    guard.write_text('#!/bin/sh\ntouch "$HOME/unexpected-launchctl"\nexit 99\n')
    guard.chmod(0o755)
    proc = subprocess.run(
        ["/bin/bash", str(src / INSTALLER)],
        capture_output=True,
        check=False,
        env={"HOME": str(home), "PATH": f"{tmp_path}:/usr/bin:/bin"},
    )
    assert not (home / "unexpected-launchctl").exists()
    assert (proc.returncode == 0) == (broken is None), proc.stderr
    for name, target in targets.items():
        assert target.read_bytes() == ((src / name).read_bytes() if not broken else b"old copy")
    if not broken:
        assert targets[LAUNCHER].stat().st_mode & 0o777 == 0o755


def test_plist_schedule_weekdays_0950_and_1830():
    import plistlib

    with (DEPLOY / PLIST).open("rb") as f:
        data = plistlib.load(f)
    assert data["Label"] == "com.user.qts-data-canary"
    assert data["RunAtLoad"] is False
    assert data["ProgramArguments"][1].endswith(f".local/bin/{LAUNCHER}")
    slots = {(d["Hour"], d["Minute"], d["Weekday"]) for d in data["StartCalendarInterval"]}
    expected = {(h, m, w) for h, m in ((9, 50), (18, 30)) for w in range(1, 6)}
    assert slots == expected
    assert len(data["StartCalendarInterval"]) == 10


def test_launcher_env_whitelist_and_no_value_leak(tmp_path, monkeypatch):
    mod = _load_launcher()
    env_file = tmp_path / ".env"
    env_file.write_text(
        "\n".join(
            [
                "# comment",
                "DATABASE_URL=postgresql://u:p@127.0.0.1:15432/db",
                "export CANARY_DATABASE_URL='postgresql://user:password@localhost:15432/db2'",
                'FEISHU_WEBHOOK="https://hooks.example/x"',
                "OTHER_SECRET=should-not-be-loaded",
                "EMPTY_KEY=",
            ]
        ),
        encoding="utf-8",
    )
    loaded = mod.load_env_file(env_file)
    assert set(loaded) == {"DATABASE_URL", "CANARY_DATABASE_URL", "FEISHU_WEBHOOK"}
    assert loaded["CANARY_DATABASE_URL"] == "postgresql://user:password@localhost:15432/db2"
    assert "OTHER_SECRET" not in loaded
    assert mod._sanitize("connect postgresql://u:p@127.0.0.1:15432/db failed") == (
        "connect postgresql://***@127.0.0.1:15432/db failed"
    )


def test_launcher_passes_through_exit_code_and_logs(tmp_path, monkeypatch):
    mod = _load_launcher()
    log_dir = tmp_path / "logs"
    log_file = log_dir / "qts-data-canary.log"
    monkeypatch.setattr(mod, "LOG_DIR", log_dir)
    monkeypatch.setattr(mod, "_LOG_FILE", log_file)
    fake_script = tmp_path / "canary_data_sources.py"
    fake_script.write_text(
        "import sys\nprint('boom postgresql://user:password@localhost/db')\nsys.exit(3)\n"
    )
    monkeypatch.setattr(mod, "SCRIPT", fake_script)
    monkeypatch.setattr(mod, "ENV_FILE", tmp_path / "missing.env")
    monkeypatch.setattr(sys, "argv", [LAUNCHER])

    assert mod.main() == 3
    text = log_file.read_text(encoding="utf-8")
    assert "退出码=3" in text
    assert "user:password@" not in text and "postgresql://***@localhost/db" in text


def test_launcher_missing_script_fails_loudly(tmp_path, monkeypatch):
    mod = _load_launcher()
    log_dir = tmp_path / "logs"
    log_file = log_dir / "qts-data-canary.log"
    monkeypatch.setattr(mod, "LOG_DIR", log_dir)
    monkeypatch.setattr(mod, "_LOG_FILE", log_file)
    monkeypatch.setattr(mod, "SCRIPT", tmp_path / "nope.py")
    assert mod.main() == 1
    assert "探针脚本不存在" in log_file.read_text(encoding="utf-8")
