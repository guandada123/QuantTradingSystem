"""ReportService 排名 mixin：Walk-Forward 可信判据与候选排序。"""

from .contracts import _ReportServiceContract


class _RankingMixin(_ReportServiceContract):
    """Walk-Forward 判据与排序规则"""

    # Walk-Forward 判可信的门槛。四处（wf_passed / wf_label / _wf_rank_score /
    # 飞书卡片）此前各用各的判据且互相矛盾，现统一走 _wf_is_trustworthy()。
    #
    # overfit_ratio 的语义（backtest_engine_v2.walk_forward）：
    #   mean(测试期夏普 / 训练期夏普)，1.0 = 样本外完全保持，负值 = 方向反转。
    # 实测 2026-09-04 的 30 个候选：
    #   min=-59.43  中位=-0.50  max=88.75；负值 17/30；>=0.5 的仅 7/30
    # 而旧的 wf_passed 判据是 `ratio <= 0.2` → 21/30 "通过"，把 -59 也算通过。
    WF_MIN_STABILITY: float = 50.0
    WF_MIN_OVERFIT_RATIO: float = 0.5

    @classmethod
    def _wf_is_trustworthy(cls, wf: dict | None) -> bool:
        """Walk-Forward 结果是否可信。三道闸，缺一不可：

        1. **稳定性** `stability >= 50`：过半的滚动窗口样本外盈利。
        2. **样本外未显著劣化** `overfit_ratio >= 0.5`：至少保留一半样本内优势。
        3. **样本外净盈利** `wf_return > 0`：复合样本外收益为正。

        第 3 道闸的理由（2026-09-04 实测补上）：前两道挡不住两类漏网——
          - **比值爆炸**：`ratio = test_sharpe / train_sharpe`，训练期夏普趋近 0 时
            分母极小，ratio 会飙到几十上百（实测 73.59 / 88.75）。这表示
            "样本内本来就没优势"，不是"样本外保持得好"。
          - **盈亏不对称**：过半窗口小赚 + 一次大亏 → stability 高但净收益为负。
        净收益为正才是"样本外真的赚到钱"的直接证据。

        ⚠️ 2026-09-04 修复：此前四处判据互相矛盾，且其中三处方向是反的——
          - wf_passed  : `stability>=50 且 ratio <= 0.2` → 把 ratio=-59 判为通过
          - wf_label   : `stability>=50 且 ratio >  0.2` → 与上一条正好相反
          - _is_overfit: `ratio > 0.2` 判为过拟合并硬排除 → 把 ratio=0.9（好）排除掉
          - _wf_rank_score: 同 wf_passed，给 ratio=-59 的策略打满权重（决定 Top5 排序）
        同一份数据能同时得出"通过"和"过拟合"两个结论。现统一到本函数。
        """
        if not wf:
            return False
        # bool() 是必需的：wf 是未定型 dict，三个 .get() 都是 Any → 不包一层则函数
        # 声明返回 bool 却实际返回 Any（mypy no-any-return），语义不变。
        return bool(
            wf.get("stability", 0) >= cls.WF_MIN_STABILITY
            and wf.get("overfit_ratio", 0) >= cls.WF_MIN_OVERFIT_RATIO
            and wf.get("wf_return", 0) > 0
        )

    @classmethod
    def _wf_rank_score(cls, rec: dict, wf_validated: dict) -> float:
        """排名权重。三档：验证可信 > 验证但不达标 > 未验证。

        2026-09-04：从 generate_daily_report 的嵌套闭包提到类方法上 ——
        闭包形态无法单测，两次判据反转都栽在这个测试盲区里。
        """
        wf = wf_validated.get(f"{rec['ts_code']}|{rec['strategy']}")
        if wf:
            # ⚠️ 2026-09-04 修复：此处原为 `stability>=50 and ratio <= 0.2`，
            # 与 wf_passed / wf_label 判据各异。旧判据会给 ratio=-59
            # （样本外方向反转，最差的一类）打满权重，而 ratio=0.9（样本外
            # 保留 90%，最好）反而只拿 0.5 折 —— 排序方向完全反了。
            # 统一走 _wf_is_trustworthy()。
            if cls._wf_is_trustworthy(wf):
                return float(wf["wf_return"] * (wf["stability"] / 100))
            # 验证过但不达标：折扣必须与稳定性**叠加**，不能替换掉稳定性缩放。
            # 2026-09-04 修复：原为 `wf_return * 0.5`（平折），导致 stability=40%
            # 的劣化策略拿 0.5、stability=60% 的可信策略只拿 0.6 —— 几乎无差别，
            # 于是 Top1 长期被"⚠️ 样本外劣化"占据（实测 000415.SZ，
            # stability=40% 且 ratio=73.59 的比值爆炸条目）。
            # 改为叠加后：40% 劣化 → ×0.2，60% 可信 → ×0.6，差 3 倍。
            return float(wf["wf_return"] * (wf["stability"] / 100) * 0.5)
        return float(rec["sharpe"] * 0.1)  # 未验证的原始 Sharpe 严重打折

    # Top 名单的最低交易笔数，逐级放宽（见 generate_daily_report 的挑选逻辑）。
    # 单笔回测的 sharpe / win_rate 是纯噪声（win_rate 恒为 0% 或 100%），
    # 必须优先挑够笔数的；全池都不够时才逐级退让，并靠 low_sample 标记暴露。
    MIN_TRADES_TIERS: tuple[int, ...] = (5, 3, 1)

    @classmethod
    def _rank_trades_first(cls, records: list[dict], score_key, limit: int) -> list[dict]:
        """排序：笔数档位优先，档内按 score_key 降序，取前 limit 条。

        为什么必须"档位优先"而不是"按分排序后过滤"：
        分数（sharpe / rank_score）与交易笔数**不同量纲可比** —— 单笔回测的 sharpe
        没有分母约束，一笔 +20% 就能算出 46；8 笔、胜率 37.5% 的真实策略只有 4.5。
        按分数硬排必然让噪声赢。所以先把候选按笔数分档，只在**同档内部**比分数。

        为什么不能"逐档过滤、该档不够就整档丢弃"：
        放宽到下一档时反而会把上一档够格的候选挤掉（实测 10 条够格 + 100 条噪声时，
        退到最后一档会退化成纯分数排序，10 条够格的全丢）。
        故用复合键 (档位, -分数) 一次排序，天然保证高档在前且不会被挤掉。
        """
        tiers = sorted(cls.MIN_TRADES_TIERS, reverse=True)  # 门槛降序 [5, 3, 1]

        def _sort_key(rec: dict) -> tuple[int, float]:
            n = rec.get("total_trades", 0)
            tier = len(tiers)
            for idx, t in enumerate(tiers):
                if n >= t:
                    tier = idx  # 0 = 最高档
                    break
            return (tier, -float(score_key(rec)))

        return sorted(records, key=_sort_key)[:limit]

    @classmethod
    def _select_wf_candidates(cls, all_results: list[dict], limit: int = 50) -> list[dict]:
        """挑选进入 Walk-Forward 的候选：先按交易笔数分档，档内按 sharpe 排。

        WF 名额有限（30 个），必须花在**统计上有意义**的候选上。
        原实现 `sorted(all_results, key=sharpe)[:50]`：而 raw sharpe 最高的恰恰是
        total_trades=1 的运气单 → 30 个名额**全被噪声占满**，真正够格的候选一个都没
        验证到（Top5 因此全标「⚪ 未验证」，wf_passed 长期只有 2~5）。
        """
        return cls._rank_trades_first(all_results, lambda r: r.get("sharpe", 0), limit)
