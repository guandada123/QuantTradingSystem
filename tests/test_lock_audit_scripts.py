"""S2：服务 pin 审计编排与 pip freeze 过滤脚本回归测试（不联网）。"""

from __future__ import annotations

import importlib.util
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]


def _load(name: str, rel: str):
    spec = importlib.util.spec_from_file_location(name, REPO / rel)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _fake_audit_script(tmp_path: Path) -> Path:
    script = tmp_path / "fake_audit.py"
    script.write_text(
        """import pathlib, sys
root = pathlib.Path(sys.argv[sys.argv.index("--root") + 1])
allow_rel = sys.argv[sys.argv.index("--allowlist") + 1]
assert (root / allow_rel).is_file(), "allowlist not copied"
text = (root / "requirements.lock").read_text(encoding="utf-8")
print("fake-audit:", text.strip().splitlines()[0])
if "FORCE_RC_1" in text:
    sys.exit(1)
if "FORCE_RC_2" in text:
    sys.exit(2)
""",
        encoding="utf-8",
    )
    return script


def test_audit_target_passes_and_propagates_exit_codes(tmp_path):
    mod = _load("audit_service_pins", "scripts/audit_service_pins.py")
    fake = _fake_audit_script(tmp_path)
    allowlist = tmp_path / "allowlist.json"
    allowlist.write_text('{"entries": []}', encoding="utf-8")

    for marker, expected in (("ok", 0), ("FORCE_RC_1", 1), ("FORCE_RC_2", 2)):
        target = tmp_path / f"pinned-{marker}.txt"
        target.write_text(f"fastapi==0.162.0  # {marker}\n", encoding="utf-8")
        assert mod.audit_target(target, fake, allowlist) == expected


def test_audit_all_fails_closed_on_missing_or_failing_target(tmp_path):
    mod = _load("audit_service_pins", "scripts/audit_service_pins.py")
    fake = _fake_audit_script(tmp_path)
    allowlist = tmp_path / "allowlist.json"
    allowlist.write_text('{"entries": []}', encoding="utf-8")
    repo = tmp_path / "repo"
    (repo / "svc-a").mkdir(parents=True)
    (repo / "svc-b").mkdir(parents=True)
    (repo / "svc-a" / "requirements.pinned.txt").write_text("pkg==1.0.0\n")
    (repo / "svc-b" / "constraints.txt").write_text("pkg==1.0.0 # FORCE_RC_1\n")

    assert mod.audit_all(["svc-a/requirements.pinned.txt"], fake, allowlist, repo_root=repo) == 0
    assert mod.audit_all(["svc-b/constraints.txt"], fake, allowlist, repo_root=repo) == 1
    rc = mod.audit_all(
        ["svc-a/requirements.pinned.txt", "missing/constraints.txt"],
        fake,
        allowlist,
        repo_root=repo,
    )
    assert rc == 2


def test_filter_frozen_lines_removes_local_and_editable_sources():
    mod = _load("filter_frozen_for_pip_audit", "scripts/filter_frozen_for_pip_audit.py")
    text = "\n".join(
        [
            "fastapi==0.162.0",
            "starlette==1.10.0",
            "-e git+https://github.com/guandada123/QuantTradingSystem.git#egg=qts",
            "quanttradingsystem @ file:///home/runner/work/QTS",
            "something @ git+https://github.com/x/y.git",
            "# comment",
            "",
            "uvicorn[standard]==0.54.0",
        ]
    )
    assert mod.filter_frozen_lines(text) == [
        "fastapi==0.162.0",
        "starlette==1.10.0",
        "uvicorn[standard]==0.54.0",
    ]
