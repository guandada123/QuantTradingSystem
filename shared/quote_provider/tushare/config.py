"""Tushare 行情提供者常量配置。"""

TUSHARE_SINGLE_REQUEST_LIMIT = 6000
FUNDAMENTAL_WINDOW_DAYS = 10
FUNDAMENTAL_CACHE_TTL_SECONDS = 3600
# 2026-10-23：容量上限。缓存为模块级 dict、只写不清，接口接受任意 ts_code，
# 异常调用可使其无界增长。超限时按插入顺序淘汰最早的四分之一。
FUNDAMENTAL_CACHE_MAX = 8192
# daily_basic 在交易日 15:00–17:00 更新；该窗口内缓存易命中「更新前」的旧值，
# 故缩短有效期（1h → 5min），避免一次数据刷新被缓存掩盖。
FUNDAMENTAL_REFRESH_HOURS = (15, 17)
FUNDAMENTAL_CACHE_TTL_IN_REFRESH = 300
