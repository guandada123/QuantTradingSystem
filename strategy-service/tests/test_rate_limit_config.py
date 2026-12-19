"""限流中间件令牌桶容量：测试环境放宽，生产默认 60/60。"""

from __future__ import annotations

from main import _rate_limit_max_requests, app

from shared.rate_limiter import RateLimitMiddleware


def test_rate_limit_capacity_relaxed_only_in_test_env(monkeypatch):
    monkeypatch.setenv("ENV", "test")
    assert _rate_limit_max_requests() == 100000
    monkeypatch.setenv("ENV", "testing")
    assert _rate_limit_max_requests() == 100000
    for env in ("production", "prod", "dev", "development", ""):
        monkeypatch.setenv("ENV", env)
        assert _rate_limit_max_requests() == 60
    monkeypatch.delenv("ENV", raising=False)
    assert _rate_limit_max_requests() == 60


def test_app_rate_limit_middleware_uses_relaxed_capacity_in_test_env():
    entries = [m for m in app.user_middleware if getattr(m, "cls", None) is RateLimitMiddleware]
    assert entries, "RateLimitMiddleware 未注册"
    assert entries[0].kwargs.get("max_requests") == 100000
    assert entries[0].kwargs.get("window_seconds") == 60
