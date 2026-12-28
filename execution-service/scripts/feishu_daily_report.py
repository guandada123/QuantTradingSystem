"""
飞书日报 + 交易日志联动脚本（试运行版）
基于实盘操作回溯审计报告的优化清单 #10-11。

功能：
  1. 每日17:00扫描持仓，运行全部11条高级风控规则
  2. 生成"卖飞/接飞刀/持仓风险/冷却违规"飞书日报卡片
  3. 每笔交易自动写交易日志（入场依据/风控位/退出计划）
  4. 联动 thesis_tracker 记录投资逻辑兑现情况

运行方式：
  python scripts/feishu_daily_report.py
"""

import asyncio
import json
import os
import re
import sys
from datetime import date, datetime
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(__file__)), "shared"))

from services.advanced_risk_rules import (
    AdvancedRiskChecker,
    RuleAction,
    RuleCheckResult,
    RuleSeverity,
    create_portfolio_holding_from_dict,
    extract_live_holdings,
    extract_total_asset,
)

from shared.feishu_webhook import verify_feishu_webhook_response
from shared.risk_config import RiskConfig
from shared.stock_symbol import tencent_symbol

# ─── 路径配置 ───
WORK_DIR = Path(os.path.dirname(os.path.dirname(__file__)))
PORTFOLIO_PATH = os.getenv(
    "QTS_PORTFOLIO_PATH", str(WORK_DIR / "shared" / "claw_data" / "portfolio.json")
)
# 实盘账户权威源（国金证券）与模拟盘**不是同一个文件**。
# 历史事故：本脚本原从模拟盘文件取 `live.holdings`（该文件无 live 字段）→ 实盘块恒空。
LIVE_PORTFOLIO_CANDIDATES = [
    p
    for p in (
        os.getenv("QTS_LIVE_PORTFOLIO_PATH", ""),
        str(Path.home() / "WorkBuddy" / "Claw" / ".workbuddy" / "data" / "user" / "portfolio.json"),
        str(WORK_DIR / "shared" / "claw_data" / "live_portfolio.json"),
    )
    if p
]
TRADE_LOG_PATH = os.getenv(
    "QTS_TRADE_LOG_PATH", str(WORK_DIR / "shared" / "claw_data" / "trade_log.json")
)


def _load_repo_dotenv() -> None:
    """cron 环境没有 FEISHU_WEBHOOK：从仓库根 .env 补齐缺失变量（不覆盖已注入值）。

    2026-12-28：17:00 cron 实跑只打印「飞书卡片预览」未发送（该环境变量为空），
    风控日报从未真正到群；本函数让脚本自带 .env 读取，不依赖 shell/cron 注入。
    """
    env_path = Path(__file__).resolve().parents[2] / ".env"
    if not env_path.is_file():
        return
    try:
        lines = env_path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return
    for raw in lines:
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


_load_repo_dotenv()
FEISHU_WEBHOOK = os.getenv("FEISHU_WEBHOOK", os.getenv("QTS_FEISHU_WEBHOOK_URL", ""))

_ZH_PUNCT_MAP = {",": "，", ";": "；", ":": "：", "!": "！", "?": "？"}


def _normalize_zh_punct(text: str) -> str:
    """半角括号包中文 → 全角（）；中文后紧跟半角 , ; : ! ? → 全角（与 push_card 同口径）。"""
    if not isinstance(text, str) or not text:
        return text
    cur = text
    for _ in range(3):
        nxt = re.sub(r"\(([^()\n]*[\u4e00-\u9fff][^()\n]*)\)", r"（\1）", cur)
        if nxt == cur:
            break
        cur = nxt
    cur = re.sub(
        r"([\u4e00-\u9fff])([,;:!?])",
        lambda m: m.group(1) + _ZH_PUNCT_MAP[m.group(2)],
        cur,
    )
    return re.sub(r"([\u4e00-\u9fff])\.(?![\d.])", r"\1。", cur)


def _load_json_if_exists(path: str) -> dict:
    """读 JSON；不存在/损坏返回 {}（调用方据空值显式提示，勿静默当无持仓）。"""
    if not os.path.exists(path):
        return {}
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError) as e:
        print(f"  [WARN] JSON 解析失败 {path}: {e}")
        return {}


def _resolve_live_path() -> str | None:
    for p in LIVE_PORTFOLIO_CANDIDATES:
        if os.path.exists(p):
            return p
    return None


async def _fetch_market_data(symbol: str) -> dict:
    """拉实时行情（失败返回 {} → 由调用方回退组合快照价，不中断日报）。"""
    try:
        from services.market_data_provider import MarketDataProvider

        return await MarketDataProvider().fetch_market_data(symbol)
    except Exception as e:  # noqa: BLE001 - 行情源失败不应让整份日报失败
        print(f"  [WARN] 行情获取失败 {symbol}: {e}")
        return {}


def _resolve_price(market_data: dict, holding: dict) -> float:
    """风控判定用价：优先实时价，缺则回退组合快照价（可能滞后）。"""
    rt = (market_data or {}).get("current_price")
    if rt:
        return float(rt)
    return float(holding.get("current_price", 0) or 0)


# ─── 交易日志 ───


class TradeLogger:
    """每笔交易写入结构化日志，联动 thesis tracker"""

    def __init__(self, log_path: str):
        self.log_path = log_path
        self.entries = self._load()

    def _load(self) -> list:
        if os.path.exists(self.log_path):
            try:
                with open(self.log_path, encoding="utf-8") as f:
                    return json.load(f)
            except (OSError, json.JSONDecodeError):
                return []
        return []

    def _save(self):
        os.makedirs(os.path.dirname(self.log_path), exist_ok=True)
        with open(self.log_path, "w", encoding="utf-8") as f:
            json.dump(self.entries, f, ensure_ascii=False, indent=2)

    def log_entry(
        self,
        symbol: str,
        name: str,
        action: str,  # BUY / SELL / ADJUST
        price: float,
        shares: int,
        reason: str,
        target_price: float | None = None,
        stop_price: float | None = None,
        exit_plan: str | None = None,
        thesis: str | None = None,
    ) -> dict:
        entry = {
            "id": f"T{len(self.entries) + 1:04d}",
            "symbol": symbol,
            "name": name,
            "action": action,
            "price": price,
            "shares": shares,
            "amount": round(price * shares, 2),
            "reason": reason,
            "target_price": target_price,
            "stop_price": stop_price,
            "exit_plan": exit_plan,
            "thesis": thesis,
            "timestamp": datetime.now().isoformat(),
            "date": date.today().isoformat(),
            "review_status": "pending",  # → D+3 回填结果与差异
            "review_notes": None,
        }
        self.entries.append(entry)
        self._save()
        return entry

    def log_review(self, trade_id: str, result_pnl: float, pnl_pct: float, notes: str):
        """D+3 回填交易结果"""
        for e in self.entries:
            if e["id"] == trade_id:
                e["review_status"] = "reviewed"
                e["review_notes"] = {
                    "result_pnl": round(result_pnl, 2),
                    "result_pnl_pct": round(pnl_pct, 4),
                    "notes": notes,
                    "reviewed_at": datetime.now().isoformat(),
                }
                self._save()
                return True
        return False

    def get_pending_reviews(self) -> list:
        """获取D+3待复盘交易"""
        return [
            e
            for e in self.entries
            if e["review_status"] == "pending"
            and (date.today() - datetime.fromisoformat(e["timestamp"]).date()).days >= 3
        ]

    def daily_summary(self) -> dict:
        """今日交易摘要"""
        today_str = date.today().isoformat()
        today_trades = [e for e in self.entries if e["date"] == today_str]
        return {
            "date": today_str,
            "total_trades": len(today_trades),
            "buys": sum(1 for t in today_trades if t["action"] == "BUY"),
            "sells": sum(1 for t in today_trades if t["action"] == "SELL"),
            "total_buy_amount": sum(t["amount"] for t in today_trades if t["action"] == "BUY"),
            "total_sell_amount": sum(t["amount"] for t in today_trades if t["action"] == "SELL"),
            "pending_reviews": len(self.get_pending_reviews()),
        }


# ─── 日报生成器 ───


class FeishuDailyReport:
    """生成飞书日报告警卡片"""

    def __init__(self, checker: AdvancedRiskChecker, logger: TradeLogger):
        self.checker = checker
        self.logger = logger

    def build_card(self, all_results: list[RuleCheckResult]) -> dict:
        """构建飞书交互式日报卡片"""
        critical = [r for r in all_results if r.severity == RuleSeverity.CRITICAL]
        warnings = [r for r in all_results if r.severity == RuleSeverity.WARNING]
        infos = [r for r in all_results if r.severity == RuleSeverity.INFO]

        # 卖飞统计
        sell_fly_results = [
            r for r in all_results if "卖飞" in r.rule_name or "冷却" in r.rule_name
        ]
        # 接飞刀统计
        knife_results = [r for r in all_results if "冻结" in r.rule_name or "止损" in r.rule_name]
        # 持仓风险
        position_results = [
            r for r in all_results if "仓位" in r.rule_name or "高位" in r.rule_name
        ]

        # 交易摘要
        summary = self.logger.daily_summary()

        elements = []

        # Header
        elements.append(
            {
                "tag": "markdown",
                "content": f"## 📊 每日风控日报 | {date.today().strftime('%m/%d')} {datetime.now().strftime('%H:%M')}",
            }
        )

        # 总览
        total_risk = len(critical) + len(warnings)
        elements.append(
            {
                "tag": "markdown",
                "content": (
                    f"**风险概览**： 🔴{len(critical)}严重 🟡{len(warnings)}警告 🔵{len(infos)}提示 | "
                    f"卖飞 {len(sell_fly_results)} | 接飞刀 {len(knife_results)} | 仓位 {len(position_results)}\n"
                    f"**今日交易**： 买{summary['buys']}笔(¥{summary['total_buy_amount']:,.0f}) "
                    f"卖{summary['sells']}笔(¥{summary['total_sell_amount']:,.0f}) | "
                    f"待复盘 {summary['pending_reviews']} 笔"
                ),
            }
        )
        elements.append({"tag": "hr"})

        # 严重告警
        if critical:
            elements.append({"tag": "markdown", "content": "### 🔴 严重告警"})
            for r in critical[:5]:
                elements.append({"tag": "markdown", "content": f"🔴 [{r.rule_name}] {r.message}"})
            elements.append({"tag": "hr"})

        # 警告
        if warnings:
            elements.append({"tag": "markdown", "content": "### 🟡 关注项"})
            for r in warnings[:8]:
                elements.append({"tag": "markdown", "content": f"🟡 [{r.rule_name}] {r.message}"})

        # 无异常
        if not critical and not warnings:
            elements.append({"tag": "markdown", "content": "### ✅ 全部规则通过"})

        elements.append({"tag": "hr"})

        # 2026-12-26：迁卡片 JSON 2.0；原卡片级 note → 末尾灰色 markdown 页脚
        foot = "试运行 | 自动执行: OFF | 下次检查: 明日17:00"
        elements.append({"tag": "markdown", "content": f"<font color='grey'>{foot}</font>"})
        # 2026-12-28：卡片正文统一中文标点归一（`**风险概览**:` → 全角等），
        # 避免自建 2.0 卡（不走 push_card）触发 FMT014/FMT015。
        for el in elements:
            if el.get("tag") == "markdown" and isinstance(el.get("content"), str):
                el["content"] = _normalize_zh_punct(el["content"])
        title = f"📋 风控日报 {'🔴' if critical else '🟡' if warnings else '✅'}"
        card = {
            "schema": "2.0",
            "config": {"update_multi": True, "summary": {"content": title}},
            "header": {
                "title": {"tag": "plain_text", "content": title},
                "template": "red" if critical else ("orange" if warnings else "green"),
            },
            "body": {"elements": elements},
        }
        return card

    async def send(self, card: dict) -> bool:
        if not FEISHU_WEBHOOK:
            print("[SKIP] Feishu webhook not configured")
            return False
        import httpx

        try:
            async with httpx.AsyncClient(timeout=10) as client:
                resp = await client.post(
                    FEISHU_WEBHOOK,
                    json={"msg_type": "interactive", "card": card},
                )
            ok, detail = verify_feishu_webhook_response(resp)
            if ok:
                print("  Feishu: 发送成功")
                return True
            print(f"  [ERROR] Feishu 推送失败: {detail}")
            return False
        except Exception as e:
            print(f"  [ERROR] Feishu 发送异常: {e}")
            return False


# ─── 主流程 ───


async def main():
    print(f"[{datetime.now()}] 📋 每日风控日报生成...")

    config = RiskConfig()
    checker = AdvancedRiskChecker(config)
    trade_logger = TradeLogger(TRADE_LOG_PATH)
    report = FeishuDailyReport(checker, trade_logger)

    # 加载持仓：模拟盘镜像 + 实盘账户权威源（**两个不同文件**，别混用）
    portfolio = _load_json_if_exists(PORTFOLIO_PATH)

    live_path = _resolve_live_path()
    if live_path:
        print(f"  实盘账户源: {live_path}")
    else:
        print(
            "  [WARN] 未找到实盘账户源 → 实盘检查块将跳过（候选: "
            + " | ".join(LIVE_PORTFOLIO_CANDIDATES)
            + "）"
        )
    live_portfolio = _load_json_if_exists(live_path) if live_path else {}

    all_results = []

    # 实盘持仓逐只检查
    live_holdings = extract_live_holdings(live_portfolio)
    if not live_holdings:
        print("  [WARN] 实盘持仓为空（数据源缺失或无持仓）→ 实盘检查块跳过，不代表无风险")
    total_asset = extract_total_asset(live_portfolio, "live")
    if live_holdings and total_asset <= 0:
        print("  [WARN] 实盘总资产缺失（summary/live.total_assets）→ R7 仓位上限检查将被跳过")
    for h in live_holdings:
        holding = create_portfolio_holding_from_dict(h)
        # 2026-12-16：统一走 shared.stock_symbol.tencent_symbol（市场前缀含 5 开头沪市 ETF、
        # 深市 15/16/18 与北交所 bj，避免二元前缀误判）
        symbol = tencent_symbol(h["code"])
        market_data = await _fetch_market_data(symbol)
        price = _resolve_price(market_data, h)
        position_value = h.get("shares", 0) * price

        # R6: 卖飞保留仓检查
        r6 = checker._check_sell_retention(symbol, holding, position_value, total_asset)

        # R7: 仓位上限检查
        r7 = checker._check_position_limit(symbol, holding, position_value, total_asset)

        # 全量规则（传入 position_value/total_asset，否则 run_all_checks 内的 R7 会因缺上下文跳过）
        results = checker.run_all_checks(
            symbol,
            price,
            holding,
            market_data,
            position_value=position_value,
            total_asset=total_asset,
        )
        if r6 and r6.triggered:
            results.append(r6)
        # 修正：原实现只算了 r7 却从未 append，导致 R7 永不进日报，
        # 而 build_card 里的「仓位」分区因此恒为空。r7 为 None 表示仓位正常。
        if r7 and r7.triggered:
            results.append(r7)

        all_results.extend(results)

    # 模拟盘持仓检查（兼容扁平 positions 与 sim 包裹两种格式）
    sim_positions = (
        portfolio.get("positions") or portfolio.get("sim", {}).get("positions", {}) or {}
    )
    sim_total = extract_total_asset(portfolio, "sim")
    if sim_positions and sim_total <= 0:
        print("  [WARN] 模拟盘 initial_capital 缺失 → R7 仓位上限检查将被跳过")
    for code, p in sim_positions.items():
        holding = create_portfolio_holding_from_dict(
            {
                "code": code,
                "name": p.get("name", ""),
                "shares": p.get("shares", 0),
                "avg_cost": p.get("avg_cost", 0),
                "current_price": p.get("current_price", 0),
                "buy_date": p.get("first_buy_date", ""),
            }
        )
        symbol = tencent_symbol(code)
        market_data = await _fetch_market_data(symbol)
        price = _resolve_price(market_data, p)
        position_value = p.get("shares", 0) * price
        results = checker.run_all_checks(
            symbol,
            price,
            holding,
            market_data,
            position_value=position_value,
            total_asset=sim_total,
        )
        all_results.extend(results)

    # 待复盘提醒
    pending = trade_logger.get_pending_reviews()
    if pending:
        # 修（2026-10-11）：原实现在此 `from ... import RuleSeverity` 局部导入，
        # 使 RuleSeverity 成为 main() 的局部名 → pending 为空时该 import 不执行，
        # 末尾 `RuleSeverity.CRITICAL` 抛 NameError（无待复盘时必崩）。
        # 三者已在模块顶部导入，此处删除局部导入。
        names_str = "、".join([f"{t['name']}({t['id']})" for t in pending[:5]])

        all_results.append(
            RuleCheckResult(
                rule_id="R11_TRADE_REVIEW",
                rule_name="交易复盘提醒",
                severity=RuleSeverity.INFO,
                action=RuleAction.ALERT_ONLY,
                triggered=True,
                symbol="",
                message=f"📝 待复盘交易 {len(pending)} 笔: {names_str}",
                details={"pending_count": len(pending)},
            )
        )

    # 生成并发送日报
    card = report.build_card(all_results)

    if FEISHU_WEBHOOK:
        if not await report.send(card):
            raise RuntimeError("飞书日报推送失败")
    else:
        print(f"\n[飞书卡片预览] {json.dumps(card, ensure_ascii=False)[:500]}...")

    print(
        f"[{datetime.now()}] ✅ 日报完成: {len(all_results)} 条规则检查, "
        f"{sum(1 for r in all_results if r.severity == RuleSeverity.CRITICAL)}严重"
    )


if __name__ == "__main__":
    asyncio.run(main())
