"""DataService 模块级常量与跨实例共享的熔断状态。"""

# ── 降级链熔断（2026-09-01 建立 v1，同日 run#58 修正为 v2）──
# v1 背景实证：Tushare daily 限 50 次/分钟，日行情刷新遍历 4494 只标的，
# 降级链每只都先撞一次 Tushare → 单日 4494 次 100% 失败调用、
# 任务耗时 643.8s。加冷却后实测 48 次即熔断（−98.9%）。
#
# v1 的两个缺陷（run#58 实测暴露，本次修正）：
#   ① 作用域=实例级失效：每个定时任务都 new 一个 DataService，冷却表随实例
#      一起销毁，跨任务完全无效。实证 akshare 源 24h 内被调用 48 次、
#      成功 0 次、每次白等 20.4s（重试 3 次）→ 约 16.4 分钟/天空转，
#      而大盘快照真正拿到数据靠的是第三顺位 tencent（耗时 0.07s）。
#   ② 粒度=数据源级过粗：Tushare 的限频是**按接口**的（index_daily 5 次/天
#      vs daily 50 次/分），用数据源级冷却会让 index_daily 配额耗尽
#      连带熔断整个 tushare 源，daily 无辜受罚。
#
# v2 设计：
#   · 冷却表提升为**模块级**（进程内跨 DataService 实例共享）
#   · 冷却键细化到 **(数据源, 方法)** 级
#   · 限频错误命中即熔断（v1 已验证有效）；
#     网络类错误需连续 SYSTEMIC_FAILURE_THRESHOLD 次才熔断，避免单次抖动误伤
#   · 反复失败的源按指数退避拉长冷却，最多 COOLDOWN_MAX_SECONDS
#     —— 固定 300s 在 30 分钟周期的定时任务下等于每次都重试（省不了一点）
SOURCE_COOLDOWN_SECONDS = 300
COOLDOWN_MAX_SECONDS = 6 * 3600
SYSTEMIC_FAILURE_THRESHOLD = 2

# 2026-10-23：明确属于「代码写错了」的异常类型。
# 降级链的本意是「数据源不可用就换下一个」，但如果异常来自调用方式本身有误
# （方法名拼错、属性不存在、变量未定义），继续往下换源只会把 bug 伪装成
# 「该数据源故障」——实测过一次：把 `_call_provider_with_fallback` 误写成
# `_call_with_fallback`，AttributeError 被吞，全链路静默降级到腾讯兜底，
# 日志里只有一条 warning，功能看起来正常。故此类异常在降级链中直接上抛。
PROGRAMMING_ERRORS: tuple[type[Exception], ...] = (AttributeError, NameError, UnboundLocalError)

# 模块级：进程内共享，跨 DataService 实例生效
# key = f"{source}:{method_name}"
_METHOD_COOLDOWN: dict[str, float] = {}  # → 冷却截止 epoch
_METHOD_FAILURES: dict[str, int] = {}  # → 连续系统性失败次数
