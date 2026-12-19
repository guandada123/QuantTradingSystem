# 2-1 全闭包 pin 后，Dependabot 单文件 PR 无法直接合入（2026-12-19）

## 现象

- #70（akshare）/ #72（openai）/ #73（greenlet）/ #74（websockets）/ #76（pydantic）评论 `@dependabot rebase`
  后全部变为 `CONFLICTING DIRTY`：2-1（#168）把服务 pin 从「部分 pin」改为「镜像实测全闭包固定」，并新增
  `scripts/sync_requirements_lock.py --check`（三服务同名包版本一致 / 不落后 uv.lock / 满足 pyproject 约束）。
  Dependabot 基于旧 context 的单行补丁与 main 冲突；即使无冲突，单文件改动也过不了跨服务/根锁一致性门禁。
- #71 click 8.5.1、#77 annotated-doc 0.0.6 已被 2-1 覆盖（main 已 8.5.1 / 0.0.7）。

## 处置

- 被覆盖的关闭；小版本 5 个关闭并列入 `docs/dependabot-pr-triage-2026-12-19.md`「待协调升级清单」；
  大版本（#64 pandas 3.1.1、#75 cachetools 8.0.0）保持 open 暂缓、单独立项评估。
- 升级步骤（Q8）：`uv lock --upgrade-package <pkg>` → `python scripts/sync_requirements_lock.py` →
  更新三服务 pin 全闭包 → `--check` → 全量测试 →（如需）重建镜像 → PR。

## 边界

- 不要对 dependabot 依赖 PR 只点 rebase 就等合并：先看改了哪些文件、是否满足 Q8 的「三服务 pin + 根锁」约束；
  `--check` 的跨服务一致/不落后 uv.lock 两条是硬门禁。
