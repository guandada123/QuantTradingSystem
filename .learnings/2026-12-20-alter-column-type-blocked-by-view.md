# PostgreSQL ALTER COLUMN TYPE 被依赖视图阻塞：先删视图、改列、按原定义重建（2026-12-20）

## 现象

- 执行 #203 的迁移 `docs/migrations/2026-12-20_position_price_precision.sql`（`positions.cost_price/current_price` 从 `numeric(10,2)` 扩到 `numeric(10,3)`）时报错：
  `ERROR: cannot alter type of a column used by a view or rule`，`DETAIL: rule _RETURN on view v_positions_summary depends on column "cost_price"`。
- 生产库有视图 `v_positions_summary`（定义在 `docs/init.sql`，未纳入 alembic 管理），直接引用 `positions.cost_price` 与 `current_price`；PostgreSQL 不允许在视图依赖存在时直接改列类型。

## 处置（#204 / `a8cee51`）

- 执行前用 `pg_dump -U quant_user -d quant_trading -t public.positions --no-owner --no-privileges` 备份到工作区 `.quant-desk/artifacts/positions-before-precision-20261220.sql`（3937 bytes）。
- 修改迁移 SQL 与 Alembic 008：同一事务内 `DROP VIEW IF EXISTS public.v_positions_summary` → `ALTER TABLE ... ALTER COLUMN ... TYPE numeric(10,3)` → 按 `docs/init.sql` 原定义 `CREATE OR REPLACE VIEW public.v_positions_summary` 并恢复注释。
- 生产执行成功：`information_schema` 显示两列 `numeric_scale=3`；3 行 positions 数值保持（86.420 / 22.830 / 1.000；54.770 / 13.460 / 0.800）；`v_positions_summary` 3 行；`85.476::numeric(10,3)=85.476`。
- `docs/init.sql` 同步将两列改为 `DECIMAL(10,3)`；`docs/account-source-map.md` 精度说明更新。

## 边界

- 改列类型前先查依赖对象：`SELECT DISTINCT c.relname, c.relkind FROM pg_depend d JOIN pg_class c ON c.oid=d.objid WHERE d.refobjid='public.positions'::regclass AND c.oid <> 'public.positions'::regclass;`，命中 view/rule 必须在同一事务内处理。
- 视图重建必须与 `pg_get_viewdef`（或 `docs/init.sql`）逐字一致，并在同一事务提交，避免中间态缺视图。
- 生产库可能存在仓库 alembic 链之外的视图/对象；迁移脚本要在生产等价结构上验证，不能只跑本地新库。
