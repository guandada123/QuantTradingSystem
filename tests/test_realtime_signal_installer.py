"""macOS installer acceptance tests. Use copied inputs and a temporary HOME."""

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

DEPLOY = Path(__file__).resolve().parents[1] / "scripts/deploy"
LAUNCHER = "wb-realtime-signal-launcher.py"
PLIST = "com.user.wb-realtime-signal.plist"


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
        ["/bin/bash", str(src / "install-wb-realtime-signal.sh")],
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
