"""data_fetcher 常量：腾讯/东方财富 API 基址与兼容别名。"""

# 2026-09-03: web.ifzq.gtimg.cn 被腾讯 WAF 拦截(稳定返回 HTTP 501) → 全市场回测取数全空。
# 同路径的 ifzq.gtimg.cn(无 web. 前缀) 验证可用(HTTP 200, 数据格式完全一致)。
# 保留双 host 轮转: 主域名恢复或备用域名再被封都能自愈, 不硬编码单一入口。
_TENCENT_HOSTS = (
    "https://ifzq.gtimg.cn/appstock/app/fqkline/get",
    "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get",
)
_TENCENT_BASE = _TENCENT_HOSTS[0]

_EASTMONEY_BASE = "https://push2his.eastmoney.com/api/qt/stock/kline/get"

# 向后兼容引用（允许 EnhancedBacktestEngine 通过 DataFetcher._TENCENT_BASE 访问）
_TENCENT_BASE_URL = _TENCENT_BASE
_EASTMONEY_BASE_URL = _EASTMONEY_BASE
