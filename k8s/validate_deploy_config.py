#!/usr/bin/env python3
"""部署配置契约门禁（1-0）。

与 `k8s/validate_k8s.py`（语法/引用一致性）互补，本脚本只校验**部署配置契约**，
输入为 Helm 渲染产物与 `k8s/` 静态清单：

A. 应用镜像：所有 `ghcr.io/` 镜像必须是
   `ghcr.io/guandada123/quanttradingsystem/<service>:<0.3.x|sha>`，单前缀、非 `latest`；
B. 微服务 Deployment 的 `envFrom` 必须同时包含
   `configMapRef: quant-config` 与 `secretRef: quant-secrets`；
C. Secret `quant-secrets` 必须声明
   `JWT_SECRET_KEY` / `API_KEYS` / `STRATEGY_SERVICE_API_KEY`；
D. ConfigMap `quant-config` 必须存在且 `AUTO_EXECUTE_SIGNALS="false"`，`AI_TIMEOUT_SECONDS="120"`（对齐 ai-scheduler 代码默认 OpenCode Go 推理档 120s）；
E. 渲染后的 `ENVIRONMENT` 与目标环境（dev/prod）一致；
F. Chart 的 home/sources 指向 `guandada123/QuantTradingSystem`。

用法：
  python3 k8s/validate_deploy_config.py --self-test
  python3 k8s/validate_deploy_config.py \
      --helm-dev /tmp/helm-dev.yaml --helm-prod /tmp/helm-prod.yaml \
      [--require-nonempty-secret-values]
"""

from __future__ import annotations

import argparse
import copy
import re
import sys
from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
EXPECTED_REGISTRY = "ghcr.io/guandada123/quanttradingsystem"
EXPECTED_REPO_URL = "https://github.com/guandada123/QuantTradingSystem"
APP_SERVICES = ("strategy-service", "execution-service", "ai-scheduler", "dashboard")
MICROSERVICES = ("strategy-service", "execution-service", "ai-scheduler")
REQUIRED_SECRET_KEYS = ("JWT_SECRET_KEY", "API_KEYS", "STRATEGY_SERVICE_API_KEY")
EXPECTED_TIMEZONE = "Asia/Shanghai"
EXPECTED_AI_TIMEOUT_SECONDS = "120"
ALLOWED_TAG_RE = re.compile(r"^(?:0\.3\.\d+|[0-9a-f]{7,40})$")
STATIC_MANIFEST_NAMES = (
    "strategy-service.yaml",
    "execution-service.yaml",
    "ai-scheduler.yaml",
    "dashboard.yaml",
    "configmap.yaml",
)


def _load_docs(path: Path) -> list[dict[str, Any]]:
    with path.open(encoding="utf-8") as stream:
        return [doc for doc in yaml.safe_load_all(stream) if isinstance(doc, dict)]


def _iter_deployment_containers(
    docs: list[dict[str, Any]],
) -> list[tuple[str, str, dict[str, Any]]]:
    """返回 (deployment 名, 容器名, 容器定义)，仅业务容器。"""
    result: list[tuple[str, str, dict[str, Any]]] = []
    for doc in docs:
        if doc.get("kind") != "Deployment":
            continue
        name = str((doc.get("metadata") or {}).get("name") or "?")
        spec = (doc.get("spec") or {}).get("template", {}).get("spec", {})
        for container in spec.get("containers") or []:
            if isinstance(container, dict):
                result.append((name, str(container.get("name") or "?"), container))
    return result


def _check_image(dep: str, container: str, image: str, label: str) -> list[str]:
    errors: list[str] = []
    if image.count("ghcr.io/") > 1:
        errors.append(f"[{label}] {dep}/{container} 镜像前缀重复: {image}")
    expected_prefix = f"{EXPECTED_REGISTRY}/{dep}:"
    if not image.startswith(expected_prefix):
        errors.append(
            f"[{label}] {dep}/{container} 镜像前缀不符: {image}（期望 {expected_prefix}<tag>）"
        )
    _, sep, tag = image.rpartition(":")
    if not sep or tag == "latest" or not ALLOWED_TAG_RE.match(tag):
        errors.append(
            f"[{label}] {dep}/{container} 镜像 tag 必须是 0.3.x 或 sha 且不能为 latest: {image}"
        )
    return errors


def validate_rendered_docs(
    docs: list[dict[str, Any]],
    *,
    expected_environment: str,
    label: str,
    require_nonempty_secret_values: bool = False,
    require_secret_doc: bool = True,
) -> list[str]:
    """校验一组已渲染/静态的业务 Deployment、ConfigMap、Secret。"""
    errors: list[str] = []
    deployments: dict[str, dict[str, Any]] = {}
    secret: dict[str, Any] | None = None
    configmap: dict[str, Any] | None = None

    for doc in docs:
        kind = doc.get("kind")
        name = str((doc.get("metadata") or {}).get("name") or "")
        if kind == "Deployment":
            deployments[name] = doc
        elif kind == "Secret" and name == "quant-secrets":
            secret = doc
        elif kind == "ConfigMap" and name == "quant-config":
            configmap = doc

    for dep in APP_SERVICES:
        if dep not in deployments:
            errors.append(f"[{label}] 缺少 Deployment {dep}")

    for dep, container, body in _iter_deployment_containers(docs):
        image = str(body.get("image") or "")
        if not image:
            errors.append(f"[{label}] {dep}/{container} 缺少 image")
        elif image.startswith("ghcr.io/"):
            errors.extend(_check_image(dep, container, image, label))
        if dep not in APP_SERVICES:
            continue
        env = {
            str(item.get("name")): str(item.get("value"))
            for item in body.get("env") or []
            if isinstance(item, dict) and item.get("name")
        }
        if dep in MICROSERVICES and container == dep:
            if env.get("ENVIRONMENT") != expected_environment:
                errors.append(
                    f"[{label}] {dep} ENVIRONMENT={env.get('ENVIRONMENT')!r}，"
                    f"期望 {expected_environment!r}"
                )
            if env.get("TZ") != EXPECTED_TIMEZONE:
                errors.append(f"[{label}] {dep} TZ={env.get('TZ')!r}，期望 {EXPECTED_TIMEZONE!r}")

    for dep in MICROSERVICES:
        doc = deployments.get(dep)
        if doc is None:
            continue
        spec = (doc.get("spec") or {}).get("template", {}).get("spec", {})
        container = next(
            (
                item
                for item in spec.get("containers") or []
                if isinstance(item, dict) and item.get("name") == dep
            ),
            None,
        )
        if container is None:
            errors.append(f"[{label}] {dep} 缺少同名业务容器")
            continue
        env_from = container.get("envFrom") or []
        has_configmap = any(
            isinstance(item, dict)
            and isinstance(item.get("configMapRef"), dict)
            and item["configMapRef"].get("name") == "quant-config"
            for item in env_from
        )
        has_secret = any(
            isinstance(item, dict)
            and isinstance(item.get("secretRef"), dict)
            and item["secretRef"].get("name") == "quant-secrets"
            for item in env_from
        )
        if not has_configmap:
            errors.append(f"[{label}] {dep} envFrom 缺少 configMapRef: quant-config")
        if not has_secret:
            errors.append(f"[{label}] {dep} envFrom 缺少 secretRef: quant-secrets")

    if secret is None:
        if require_secret_doc:
            errors.append(f"[{label}] 缺少 Secret quant-secrets")
    else:
        string_data = secret.get("stringData") or {}
        data = secret.get("data") or {}
        keys = set(string_data) | set(data)
        for key in REQUIRED_SECRET_KEYS:
            if key not in keys:
                errors.append(f"[{label}] Secret quant-secrets 缺少键 {key}")
            elif require_nonempty_secret_values and not str(string_data.get(key) or "").strip():
                errors.append(f"[{label}] Secret quant-secrets 键 {key} 值为空")

    if configmap is None:
        errors.append(f"[{label}] 缺少 ConfigMap quant-config")
        return errors
    config_data = configmap.get("data")
    if not isinstance(config_data, dict):
        errors.append(f"[{label}] ConfigMap quant-config 缺少 data")
    elif "AUTO_EXECUTE_SIGNALS" not in config_data:
        errors.append(f"[{label}] ConfigMap quant-config 缺少 AUTO_EXECUTE_SIGNALS")
    elif str(config_data.get("AUTO_EXECUTE_SIGNALS")) != "false":
        errors.append(
            f"[{label}] ConfigMap quant-config AUTO_EXECUTE_SIGNALS="
            f"{config_data.get('AUTO_EXECUTE_SIGNALS')!r}，期望 'false'"
        )
    if "AI_TIMEOUT_SECONDS" not in config_data:
        errors.append(f"[{label}] ConfigMap quant-config 缺少 AI_TIMEOUT_SECONDS")
    elif str(config_data.get("AI_TIMEOUT_SECONDS")) != EXPECTED_AI_TIMEOUT_SECONDS:
        errors.append(
            f"[{label}] ConfigMap quant-config AI_TIMEOUT_SECONDS="
            f"{config_data.get('AI_TIMEOUT_SECONDS')!r}，期望 {EXPECTED_AI_TIMEOUT_SECONDS!r}"
        )
    return errors


def validate_chart_metadata(chart_path: Path) -> list[str]:
    path = chart_path / "Chart.yaml"
    if not path.exists():
        return [f"[chart] 缺少 {path}"]
    chart = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    errors: list[str] = []
    home = str(chart.get("home") or "").rstrip("/")
    if home != EXPECTED_REPO_URL:
        errors.append(f"[chart] Chart.yaml home={home!r}，期望 {EXPECTED_REPO_URL!r}")
    sources = [str(item).rstrip("/") for item in chart.get("sources") or []]
    if EXPECTED_REPO_URL not in sources:
        errors.append(f"[chart] Chart.yaml sources 未包含 {EXPECTED_REPO_URL!r}: {sources}")
    return errors


def validate_static_k8s(k8s_dir: Path) -> list[str]:
    docs: list[dict[str, Any]] = []
    for name in STATIC_MANIFEST_NAMES:
        path = k8s_dir / name
        if not path.exists():
            docs = []
            break
        docs.extend(_load_docs(path))
    errors = validate_rendered_docs(
        docs, expected_environment="prod", label="k8s-static", require_secret_doc=False
    )
    example = k8s_dir / "secrets.yaml.example"
    if not example.exists():
        errors.append("[k8s-static] 缺少 secrets.yaml.example")
    else:
        sample = yaml.safe_load(example.read_text(encoding="utf-8")) or {}
        keys = set(sample.get("stringData") or {})
        for key in REQUIRED_SECRET_KEYS:
            if key not in keys:
                errors.append(f"[k8s-static] secrets.yaml.example 缺少键 {key}")
    return errors


# ── Self-test：证明每条断言都能被反例击破（可证伪） ──


def _baseline_docs(environment: str = "prod") -> list[dict[str, Any]]:
    docs: list[dict[str, Any]] = [
        {
            "apiVersion": "v1",
            "kind": "ConfigMap",
            "metadata": {"name": "quant-config"},
            "data": {
                "AUTO_EXECUTE_SIGNALS": "false",
                "AI_TIMEOUT_SECONDS": EXPECTED_AI_TIMEOUT_SECONDS,
            },
        },
        {
            "apiVersion": "v1",
            "kind": "Secret",
            "metadata": {"name": "quant-secrets"},
            "stringData": {
                "JWT_SECRET_KEY": "dummy-jwt",
                "API_KEYS": "dummy-key",
                "STRATEGY_SERVICE_API_KEY": "dummy-key",
            },
        },
    ]
    for svc in APP_SERVICES:
        container: dict[str, Any] = {
            "name": svc,
            "image": f"{EXPECTED_REGISTRY}/{svc}:0.3.0",
            "env": [],
        }
        if svc in MICROSERVICES:
            container["env"] = [
                {"name": "ENVIRONMENT", "value": environment},
                {"name": "TZ", "value": EXPECTED_TIMEZONE},
            ]
            container["envFrom"] = [
                {"configMapRef": {"name": "quant-config"}},
                {"secretRef": {"name": "quant-secrets"}},
            ]
        docs.append(
            {
                "apiVersion": "apps/v1",
                "kind": "Deployment",
                "metadata": {"name": svc},
                "spec": {"template": {"spec": {"containers": [container]}}},
            }
        )
    return docs


def _find_deployment(docs: list[dict[str, Any]], name: str) -> dict[str, Any]:
    for doc in docs:
        if doc.get("kind") == "Deployment" and doc["metadata"]["name"] == name:
            return doc
    raise AssertionError(name)


def _secret_doc(docs: list[dict[str, Any]]) -> dict[str, Any]:
    for doc in docs:
        if doc.get("kind") == "Secret":
            return doc
    raise AssertionError("secret")


def _configmap_doc(docs: list[dict[str, Any]]) -> dict[str, Any]:
    for doc in docs:
        if doc.get("kind") == "ConfigMap":
            return doc
    raise AssertionError("configmap")


def run_self_test() -> list[str]:
    failures: list[str] = []
    baseline = _baseline_docs("prod")
    if errs := validate_rendered_docs(baseline, expected_environment="prod", label="fixture"):
        return [f"baseline 不应报错，实际: {errs}"]

    cases: list[tuple[str, Any]] = []

    def case(name: str, expected: str, mutate: Any, **kwargs: Any) -> None:
        docs = copy.deepcopy(baseline)
        mutate(docs)
        errs = validate_rendered_docs(docs, expected_environment="prod", label="fixture", **kwargs)
        if not any(expected in err for err in errs):
            cases.append((name, expected, errs))  # type: ignore[arg-type]

    def _container(docs: list[dict[str, Any]], svc: str) -> dict[str, Any]:
        return _find_deployment(docs, svc)["spec"]["template"]["spec"]["containers"][0]

    case(
        "legacy_prefix",
        "镜像前缀不符",
        lambda d: _container(d, "strategy-service").update(
            {"image": "ghcr.io/quant-trading/strategy-service:0.3.0"}
        ),
    )
    case(
        "double_prefix",
        "镜像前缀重复",
        lambda d: _container(d, "execution-service").update(
            {"image": f"{EXPECTED_REGISTRY}/{EXPECTED_REGISTRY}/execution-service:0.3.0"}
        ),
    )
    case(
        "latest_tag",
        "tag 必须是",
        lambda d: _container(d, "ai-scheduler").update(
            {"image": f"{EXPECTED_REGISTRY}/ai-scheduler:latest"}
        ),
    )
    case(
        "missing_configmap_ref",
        "configMapRef",
        lambda d: _container(d, "strategy-service").update(
            {"envFrom": [{"secretRef": {"name": "quant-secrets"}}]}
        ),
    )
    case(
        "missing_secret_ref",
        "secretRef",
        lambda d: _container(d, "execution-service").update(
            {"envFrom": [{"configMapRef": {"name": "quant-config"}}]}
        ),
    )
    case(
        "missing_jwt_key",
        "JWT_SECRET_KEY",
        lambda d: _secret_doc(d)["stringData"].pop("JWT_SECRET_KEY"),
    )
    case(
        "missing_api_keys",
        "API_KEYS",
        lambda d: _secret_doc(d)["stringData"].pop("API_KEYS"),
    )
    case(
        "missing_strategy_key",
        "STRATEGY_SERVICE_API_KEY",
        lambda d: _secret_doc(d)["stringData"].pop("STRATEGY_SERVICE_API_KEY"),
    )
    case(
        "empty_secret_value",
        "值为空",
        lambda d: _secret_doc(d)["stringData"].update({"JWT_SECRET_KEY": ""}),
        require_nonempty_secret_values=True,
    )
    case(
        "wrong_environment",
        "ENVIRONMENT",
        lambda d: _container(d, "ai-scheduler")["env"][0].update({"value": "dev"}),
    )
    case(
        "wrong_timezone",
        "TZ",
        lambda d: _container(d, "execution-service")["env"][1].update({"value": "UTC"}),
    )
    case(
        "auto_execute_not_false",
        "AUTO_EXECUTE_SIGNALS",
        lambda d: _configmap_doc(d)["data"].update({"AUTO_EXECUTE_SIGNALS": "true"}),
    )
    case(
        "ai_timeout_not_120",
        "AI_TIMEOUT_SECONDS",
        lambda d: _configmap_doc(d)["data"].update({"AI_TIMEOUT_SECONDS": "30"}),
    )
    case(
        "missing_configmap",
        "缺少 ConfigMap",
        lambda d: d.remove(_configmap_doc(d)),
    )
    case(
        "missing_secret",
        "缺少 Secret",
        lambda d: d.remove(_secret_doc(d)),
    )

    failures.extend(f"{name}: 期望命中 {expected!r}，实际 {errs}" for name, expected, errs in cases)
    return failures


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="部署配置契约门禁（Helm 渲染 + k8s 静态清单）")
    parser.add_argument("--self-test", action="store_true", help="运行断言变异自检")
    parser.add_argument("--helm-dev", type=Path, help="dev values 渲染产物 YAML")
    parser.add_argument("--helm-prod", type=Path, help="prod values 渲染产物 YAML")
    parser.add_argument("--k8s-dir", type=Path, default=REPO_ROOT / "k8s")
    parser.add_argument("--chart", type=Path, default=REPO_ROOT / "helm" / "quant-trading")
    parser.add_argument(
        "--require-nonempty-secret-values",
        action="store_true",
        help="要求 prod Secret 三个键非空（CI 用 --set 注入 dummy 值时启用）",
    )
    args = parser.parse_args(argv)

    if args.self_test:
        failures = run_self_test()
        if failures:
            print("❌ self-test failed:")
            for item in failures:
                print(f"  - {item}")
            return 1
        print("✅ self-test: 14/14 变异用例均被对应断言击中")
        return 0

    if args.helm_dev is None or args.helm_prod is None:
        parser.error("需要同时提供 --helm-dev 与 --helm-prod（或使用 --self-test）")

    errors: list[str] = []
    errors.extend(
        validate_rendered_docs(
            _load_docs(args.helm_dev), expected_environment="dev", label="helm-dev"
        )
    )
    errors.extend(
        validate_rendered_docs(
            _load_docs(args.helm_prod),
            expected_environment="prod",
            label="helm-prod",
            require_nonempty_secret_values=args.require_nonempty_secret_values,
        )
    )
    errors.extend(validate_chart_metadata(args.chart))
    errors.extend(validate_static_k8s(args.k8s_dir))

    if errors:
        print(f"❌ deploy config violations: {len(errors)}")
        for err in errors:
            print(f"  - {err}")
        return 1
    print("✅ deploy config contract passed (helm dev/prod + k8s static + chart metadata)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
