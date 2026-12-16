"""
services/strategy_client.py 单元测试
覆盖: StrategyClient 的 scan_stocks / get_strategy_config 方法
"""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest


class TestStrategyClientInit:
    """StrategyClient 初始化测试"""

    def test_init_default_base_url(self):
        """默认 base_url 来自 settings"""
        from services.strategy_client import StrategyClient

        client = StrategyClient()
        assert "strategy-service" in client.base_url
        assert client.timeout == 30

    def test_init_custom_base_url(self):
        """自定义 base_url"""
        from services.strategy_client import StrategyClient

        client = StrategyClient(base_url="http://localhost:18000", timeout=60)
        assert client.base_url == "http://localhost:18000"
        assert client.timeout == 60

    def test_init_trailing_slash_stripped(self):
        """末尾斜杠被移除"""
        from services.strategy_client import StrategyClient

        client = StrategyClient(base_url="http://localhost:8000/")
        assert client.base_url == "http://localhost:8000"

    def test_init_custom_api_key(self):
        """api_key 参数生效；空字符串不带头"""
        from services.strategy_client import StrategyClient

        assert StrategyClient(base_url="http://x", api_key="secret").api_key == "secret"
        assert StrategyClient(base_url="http://x", api_key="").api_key == ""
        assert StrategyClient(base_url="http://x", api_key="")._headers().get("X-API-Key") is None

    def test_init_api_key_from_settings(self):
        """未传 api_key 时从 settings.STRATEGY_SERVICE_API_KEY 读取"""
        from unittest.mock import patch

        from services.strategy_client import StrategyClient

        with patch("services.strategy_client.settings") as mock_settings:
            mock_settings.STRATEGY_SERVICE_URL = "http://localhost:18000"
            mock_settings.STRATEGY_SERVICE_API_KEY = "cfg-key"
            client = StrategyClient()
        assert client.api_key == "cfg-key"
        assert client._headers()["X-API-Key"] == "cfg-key"


class TestStrategyClientScanStocks:
    """StrategyClient.scan_stocks() 测试"""

    @pytest.mark.asyncio
    async def test_scan_basic(self):
        """基本扫描调用"""
        from services.strategy_client import StrategyClient

        client = StrategyClient(base_url="http://localhost:18000")

        mock_candidates = [
            {"ts_code": "600519.SH", "name": "贵州茅台", "price": 1880.0},
            {"ts_code": "000858.SZ", "name": "五粮液", "price": 168.0},
        ]

        mock_post = AsyncMock()
        mock_post.return_value.status_code = 200
        mock_post.return_value.json = MagicMock(
            return_value={"data": mock_candidates},
        )

        with patch("httpx.AsyncClient.post", mock_post):
            result = await client.scan_stocks(limit=50)
            assert result == mock_candidates
            # 验证请求 URL 和参数（2026-12-16 修复：实际端点为 /api/v1/ai/scan）
            call_args = mock_post.call_args
            assert call_args[0][0] == "http://localhost:18000/api/v1/ai/scan"
            assert call_args[1]["json"]["limit"] == 50

    @pytest.mark.asyncio
    async def test_scan_with_strategy_ids(self):
        """带 strategy_ids 参数"""
        from services.strategy_client import StrategyClient

        client = StrategyClient(base_url="http://localhost:18000")

        mock_post = AsyncMock()
        mock_post.return_value.status_code = 200
        mock_post.return_value.json = MagicMock(return_value={"data": []})

        with patch("httpx.AsyncClient.post", mock_post):
            await client.scan_stocks(
                limit=20,
                strategy_ids=["ma-cross", "breakout"],
                ts_codes=["600519.SH"],
            )
            call_json = mock_post.call_args[1]["json"]
            assert call_json["strategies"] == ["ma-cross", "breakout"]
            assert call_json["pool"] == ["600519.SH"]
            assert call_json["limit"] == 20

    @pytest.mark.asyncio
    async def test_scan_without_strategy_ids(self):
        """不传 strategy_ids 时不应出现在请求体中"""
        from services.strategy_client import StrategyClient

        client = StrategyClient(base_url="http://localhost:18000")

        mock_post = AsyncMock()
        mock_post.return_value.status_code = 200
        mock_post.return_value.json = MagicMock(return_value={"data": []})

        with patch("httpx.AsyncClient.post", mock_post):
            await client.scan_stocks(limit=100)
            call_json = mock_post.call_args[1]["json"]
            assert "strategies" not in call_json
            assert "pool" not in call_json

    @pytest.mark.asyncio
    async def test_scan_uses_results_fallback(self):
        """兼容 'results' 键的响应格式"""
        from services.strategy_client import StrategyClient

        client = StrategyClient(base_url="http://localhost:18000")

        mock_post = AsyncMock()
        mock_post.return_value.status_code = 200
        mock_post.return_value.json = MagicMock(
            return_value={"results": [{"ts_code": "000001.SZ"}]},
        )

        with patch("httpx.AsyncClient.post", mock_post):
            result = await client.scan_stocks()
            assert result == [{"ts_code": "000001.SZ"}]

    @pytest.mark.asyncio
    async def test_scan_empty_list(self):
        """空结果"""
        from services.strategy_client import StrategyClient

        client = StrategyClient(base_url="http://localhost:18000")

        mock_post = AsyncMock()
        mock_post.return_value.status_code = 200
        mock_post.return_value.json = MagicMock(return_value={"data": []})

        with patch("httpx.AsyncClient.post", mock_post):
            result = await client.scan_stocks()
            assert result == []

    @pytest.mark.asyncio
    async def test_scan_http_error(self):
        """HTTP 错误时抛异常"""
        import httpx
        from services.strategy_client import StrategyClient

        client = StrategyClient(base_url="http://localhost:18000")

        mock_post = AsyncMock(
            side_effect=httpx.HTTPStatusError(
                "502 Bad Gateway",
                request=MagicMock(),
                response=MagicMock(status_code=502),
            )
        )

        with patch("httpx.AsyncClient.post", mock_post):
            with pytest.raises(httpx.HTTPStatusError):
                await client.scan_stocks()

    @pytest.mark.asyncio
    async def test_scan_success_false_raises(self):
        """HTTP 200 但业务 success=false → 抛 RuntimeError（不得当 0 候选成功）"""
        from services.strategy_client import StrategyClient

        client = StrategyClient(base_url="http://localhost:18000")
        mock_post = AsyncMock()
        mock_post.return_value.status_code = 200
        mock_post.return_value.json = MagicMock(
            return_value={"success": False, "data": [], "message": "扫描暂不可用: boom"}
        )
        with patch("httpx.AsyncClient.post", mock_post):
            with pytest.raises(RuntimeError, match="扫描暂不可用"):
                await client.scan_stocks()

    @pytest.mark.asyncio
    async def test_scan_non_list_data_raises(self):
        """响应 data 不是列表 → 抛 RuntimeError"""
        from services.strategy_client import StrategyClient

        client = StrategyClient(base_url="http://localhost:18000")
        mock_post = AsyncMock()
        mock_post.return_value.status_code = 200
        mock_post.return_value.json = MagicMock(return_value={"success": True, "data": "oops"})
        with patch("httpx.AsyncClient.post", mock_post):
            with pytest.raises(TypeError, match="不是列表"):
                await client.scan_stocks()

    @pytest.mark.asyncio
    async def test_scan_non_dict_response_raises(self):
        """响应体不是 dict → 抛 RuntimeError"""
        from services.strategy_client import StrategyClient

        client = StrategyClient(base_url="http://localhost:18000")
        mock_post = AsyncMock()
        mock_post.return_value.status_code = 200
        mock_post.return_value.json = MagicMock(return_value=["not", "dict"])
        with patch("httpx.AsyncClient.post", mock_post):
            with pytest.raises(TypeError, match="结构异常"):
                await client.scan_stocks()


class TestStrategyClientGetStrategyConfig:
    """StrategyClient.get_strategy_config() 测试"""

    @pytest.mark.asyncio
    async def test_get_config_success(self):
        """获取策略配置成功"""
        from services.strategy_client import StrategyClient

        client = StrategyClient(base_url="http://localhost:18000")

        mock_config = {
            "id": "ma-cross",
            "name": "双均线金叉",
            "params": {"fast": 5, "slow": 20},
        }

        mock_get = AsyncMock()
        mock_get.return_value.status_code = 200
        mock_get.return_value.json = MagicMock(
            return_value={"data": mock_config},
        )

        with patch("httpx.AsyncClient.get", mock_get):
            result = await client.get_strategy_config("ma-cross")
            assert result == mock_config
            call_args = mock_get.call_args
            assert "ma-cross" in call_args[0][0]

    @pytest.mark.asyncio
    async def test_get_config_not_found(self):
        """策略不存在返回空 dict"""
        from services.strategy_client import StrategyClient

        client = StrategyClient(base_url="http://localhost:18000")

        mock_get = AsyncMock()
        mock_get.return_value.status_code = 200
        mock_get.return_value.json = MagicMock(return_value={"data": {}})

        with patch("httpx.AsyncClient.get", mock_get):
            result = await client.get_strategy_config("nonexistent-strategy")
            assert result == {}


class TestStrategyClientRealtimeQuote:
    """StrategyClient.get_realtime_quote() 测试"""

    @pytest.mark.asyncio
    async def test_realtime_quote_success_with_api_key(self):
        from services.strategy_client import StrategyClient

        client = StrategyClient(base_url="http://localhost:18000", api_key="secret")
        mock_get = AsyncMock()
        mock_get.return_value.status_code = 200
        mock_get.return_value.json = MagicMock(
            return_value={"code": 0, "data": {"ts_code": "000001.SH", "close": 3200}}
        )
        with patch("httpx.AsyncClient.get", mock_get):
            data = await client.get_realtime_quote("000001.SH")
        assert data == {"ts_code": "000001.SH", "close": 3200}
        assert mock_get.call_args[0][0] == "http://localhost:18000/api/v1/stocks/realtime/000001.SH"
        assert mock_get.call_args[1]["headers"]["X-API-Key"] == "secret"

    @pytest.mark.asyncio
    async def test_realtime_quote_business_error_returns_none(self):
        from services.strategy_client import StrategyClient

        client = StrategyClient(base_url="http://localhost:18000")
        mock_get = AsyncMock()
        mock_get.return_value.status_code = 200
        mock_get.return_value.json = MagicMock(return_value={"code": 500, "data": None})
        with patch("httpx.AsyncClient.get", mock_get):
            assert await client.get_realtime_quote("000001.SH") is None

    @pytest.mark.asyncio
    async def test_realtime_quote_non_dict_raises(self):
        from services.strategy_client import StrategyClient

        client = StrategyClient(base_url="http://localhost:18000")
        mock_get = AsyncMock()
        mock_get.return_value.status_code = 200
        mock_get.return_value.json = MagicMock(return_value=["bad"])
        with patch("httpx.AsyncClient.get", mock_get):
            with pytest.raises(TypeError):
                await client.get_realtime_quote("000001.SH")
