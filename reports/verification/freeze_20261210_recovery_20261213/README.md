# 2026-12-10 冻结版物理恢复、回滚与 B01–B03 独立核验（2026-12-13）

本目录记录基于冻结版跨机复现库完成的 截至 12 月 13 日完成的技术核验凭据：隔离库物理备份/恢复、事务与发布指针回滚、查询性能实测，以及 B01–B03 业务闭环与 10 日覆盖矩阵 SQL 独立对账。

## 1. 隔离库物理恢复与发布保护实测（`recovery.json`）

- **测试隔离库**：由 `recruitment_dw_dev_zhongyang_freeze_20261210` 克隆的独立测试库 `recruitment_dw_dev_zhongyang_recovery_test_20261213`（未改动演示库状态）
- **验证脚本**：`.\.venv-dbt\Scripts\python.exe -X utf8 -m scripts.check_release_recovery --database recruitment_dw_dev_zhongyang_recovery_test_20261213 --output reports/verification/freeze_20261210_recovery_20261213/recovery.json`
- **关键结果**：
  - 幂等性校验（`idempotency`）：`passed`
  - 快照事务注入失败回滚（`snapshot_transaction_rollback`）：`passed`
  - 发布指针注入失败保护（`publication_rollback`）：`passed`
  - 拦截 `partial` 批次进入 `formal` 正式发布（`partial_formal_publication_blocked`）：`passed`
  - 物理备份 `BACKUP DATABASE ... WITH COPY_ONLY, CHECKSUM` + `RESTORE VERIFYONLY` + `RESTORE DATABASE` 到新库 `recruitment_dw_dev_restore_20261213t022703422580`：`passed`
  - 恢复后新库与原库全量批次哈希、分析构建哈希、发布指针、观察行数、日事实行数与技能对数一致性比对：`passed`
- **查询性能实测（3 次预热响应耗时）**：
  - `job_detail`（`ads.release_job_detail` 计数）：`0.069s` / `0.069s` / `0.070s`
  - `daily_skill`（`ads.release_skill_demand` Top 20）：`0.080s` / `0.080s` / `0.082s`
  - `quality_kpi`（40 构建全量 `ads.cd_quality_kpi`，120 行）：`4.540s` / `4.533s` / `4.382s`（均低于 5 秒）

## 2. B01–B03 冻结案例与 10 日覆盖 SQL 独立对账（`b01_b03_reconciliation.json`）

对照基准：[reports/analysis/business_cases_freeze_20261210/cases.json](../../analysis/business_cases_freeze_20261210/cases.json)（观察日 `20261210`，固定人群：北京 × 本科 × 开发），在 `recruitment_dw_dev_zhongyang_freeze_20261210`（`release_id=1`）逐项核对结果如下：

- **B01（岗位方向）**：北京 × 本科核心岗位 **219 条**（开发 `98`、算法/AI `85`、待分类 `11`、数据开发/分析 `10`、运维/安全 `8`、测试 `7`）——完全一致。
- **B02（技能覆盖与组合）**：开发方向有效正文分母 **98 条**（零技能命中 `20`）；Top 8 技能（Java `39`、MySQL `23`、C++ `17`、Cursor `15`、Python `14`、Redis `12`、Linux `9`、C `8`）；Python 或 Java 任一 `50`、同时 `3`、Java 与 MySQL 同时 `18`——完全一致。
- **B03（经验门槛与原文血缘）**：12 个经验分组计数（如 `3年以上` `41`、`未注明` `17`、`待确认` `4`）及 3 条 `lineage_examples`（`2242501682`、`2717831123`、`2853037190`）的批次号、原始响应路径与 64 位 SHA-256 哈希——完全一致。
- **10 日覆盖矩阵 & B04 门控**：2026-11-30 至 2026-12-10（除 12-04）共 10 个观察日的来源数、核心数与分母逐日完全一致；`ads.release_observed_change` 可比行数为 `0`。

## 3. 文件清单

- [recovery.json](recovery.json) — 物理恢复、回滚与查询耗时实测记录
- [b01_b03_reconciliation.json](b01_b03_reconciliation.json) — B01–B03、10 日覆盖与血缘独立 SQL 对账记录

冻结版可视化现场证据采用 Web。11 月 30 日 Power BI 发布 4 的刷新和 DAX 验收另见[验收结果](../main_sample_20261130/result.json)。
