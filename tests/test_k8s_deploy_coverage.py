"""k8s 清单与 deploy.sh 覆盖一致性回归测试（2026-12-16 审计，不依赖集群）。

覆盖发现并修复的问题：
  - postgres.yaml 末尾的同名占位 ConfigMap postgres-init 会在 deploy.sh
    update_postgres_init（从 docs/init.sql 生成）之后被 kubectl apply 覆盖，
    新集群建库只剩一句 CREATE EXTENSION，业务表全缺；
  - 缺 docs/init.sql 时旧逻辑只 warn 后继续，部署空库还报成功。
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[1]
K8S = REPO / "k8s"
DEPLOY = K8S / "deploy.sh"


def test_every_manifest_is_applied_by_deploy_sh():
    """k8s/*.yaml 不得有 deploy.sh 从未 apply 的孤儿清单。"""
    deploy_text = DEPLOY.read_text(encoding="utf-8")
    manifests = sorted(p.name for p in K8S.glob("*.yaml"))
    assert manifests, "k8s 目录不应为空"
    # namespace.yaml 由 create_namespace 用 kubectl create + label 显式创建（内容等价）
    not_applied = [f for f in manifests if f != "namespace.yaml" and f not in deploy_text]
    assert not_applied == [], f"以下清单从未被 deploy.sh 应用: {not_applied}"


def test_namespace_creation_matches_manifest_labels():
    ns = yaml.safe_load((K8S / "namespace.yaml").read_text(encoding="utf-8"))
    deploy_text = DEPLOY.read_text(encoding="utf-8")
    name = ns["metadata"]["name"]
    assert f'NAMESPACE="{name}"' in deploy_text
    for key, value in ns["metadata"]["labels"].items():
        assert f"{key}={value}" in deploy_text


def test_postgres_init_placeholder_configmap_removed():
    """postgres.yaml 不得再定义 postgres-init ConfigMap（否则 apply 覆盖真 init.sql）。"""
    docs = list(yaml.safe_load_all((K8S / "postgres.yaml").read_text(encoding="utf-8")))
    pairs = [(d.get("kind"), d.get("metadata", {}).get("name")) for d in docs if d]
    assert ("ConfigMap", "postgres-init") not in pairs
    text = (K8S / "postgres.yaml").read_text(encoding="utf-8")
    # StatefulSet 仍引用该 ConfigMap（改由 deploy.sh 外部创建）
    assert "name: postgres-init" in text


def test_deploy_sh_update_postgres_init_fails_closed():
    assert (REPO / "docs" / "init.sql").exists()
    text = DEPLOY.read_text(encoding="utf-8")
    m = re.search(r"update_postgres_init\(\)\s*\{(.*?)\n\}", text, re.S)
    assert m, "update_postgres_init 函数缺失"
    fn = m.group(1)
    assert "docs/init.sql" in fn
    assert "exit 1" in fn
    # 必须发生在 apply_database_infra 之前（否则 postgres pod 启动时 ConfigMap 还不存在）
    assert text.index("update_postgres_init\n") < text.index("apply_database_infra\n")
    assert text.index("update_postgres_init()") < text.index("apply_database_infra()")


def test_validate_k8s_reports_zero_errors_and_warnings():
    r = subprocess.run(
        [sys.executable, str(K8S / "validate_k8s.py")],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert r.returncode == 0, r.stdout + r.stderr
    assert "0 error(s), 0 warning(s)" in r.stdout


def test_external_configmap_whitelist_is_exactly_postgres_init():
    src = (K8S / "validate_k8s.py").read_text(encoding="utf-8")
    assert 'EXTERNAL_CONFIGMAP_NAMES = frozenset({"postgres-init"})' in src
