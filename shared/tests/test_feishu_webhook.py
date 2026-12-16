"""shared/feishu_webhook.verify_feishu_webhook_response 回归测试。"""

from shared.feishu_webhook import verify_feishu_webhook_response


class _FakeResp:
    def __init__(self, status_code=200, payload=None, text="", json_error=False):
        self.status_code = status_code
        self._payload = payload
        self.text = text
        self._json_error = json_error

    def json(self):
        if self._json_error:
            raise ValueError("not json")
        return self._payload


def test_http_200_code_zero_is_success():
    ok, detail = verify_feishu_webhook_response(_FakeResp(payload={"code": 0, "msg": "success"}))
    assert ok is True
    assert detail == "ok"


def test_legacy_status_code_zero_is_success():
    ok, _ = verify_feishu_webhook_response(_FakeResp(payload={"StatusCode": 0}))
    assert ok is True


def test_http_200_business_error_is_failure():
    ok, detail = verify_feishu_webhook_response(
        _FakeResp(payload={"code": 19024, "msg": "Key Words Not Found"})
    )
    assert ok is False
    assert "19024" in detail and "Key Words Not Found" in detail


def test_legacy_business_error_is_failure():
    ok, detail = verify_feishu_webhook_response(
        _FakeResp(payload={"StatusCode": 9499, "StatusMessage": "Bad Request"})
    )
    assert ok is False
    assert "9499" in detail and "Bad Request" in detail


def test_missing_code_is_failure():
    ok, detail = verify_feishu_webhook_response(_FakeResp(payload={"msg": "success"}))
    assert ok is False
    assert "缺少 code" in detail


def test_non_dict_payload_is_failure():
    ok, detail = verify_feishu_webhook_response(_FakeResp(payload=["ok"]))
    assert ok is False
    assert "响应结构异常" in detail


def test_non_json_200_is_failure():
    ok, detail = verify_feishu_webhook_response(_FakeResp(json_error=True))
    assert ok is False
    assert "JSON" in detail


def test_non_200_is_failure():
    ok, detail = verify_feishu_webhook_response(
        _FakeResp(status_code=500, text="Internal Server Error")
    )
    assert ok is False
    assert "HTTP 500" in detail and "Internal Server Error" in detail
