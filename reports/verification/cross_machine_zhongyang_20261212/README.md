# 冻结版跨机复现与验收记录（钟洋 / 2026-12-12）

本目录记录成员 A（钟洋）在独立 Windows 电脑上按 [组员交接指南](../../../docs/组员交接_20261210.md) 与冻结清单 [reproduction_freeze_20261210.json](../../../warehouse/reproduction_freeze_20261210.json) 完成跨机复现、幂等重跑与本机 Web 看板核验的完整凭据。

## 1. 执行基本信息与环境版本

- **执行人**：钟洋（成员 A）
- **实际执行日期**：2026-12-12（北京时间 20:26–20:54）
- **专用开发库名**：`recruitment_dw_dev_zhongyang_freeze_20261210`
- **冻结配置文件**：`warehouse/reproduction_freeze_20261210.json`
- **复现基准 Git SHA**：`a26260208b4baeb02e90c7e2f3544710bf1bb0d9`（`main`）
- **Git 版本**：`git version 2.55.0.windows.2`（仓内 `core.autocrlf=false`）
- **Python 虚拟环境**：`.venv-dbt` / `Python 3.12.14`
- **dbt 版本**：`dbt-core 1.12.6`、`dbt-sqlserver 1.12.1`
- **pyodbc 版本**：`5.3.0`
- **SQL Server 实例**：`lpc:localhost`（`MSSQLSERVER`，Windows 集成身份），`Microsoft SQL Server 2019 (RTM) - 15.0.2000.5 (X64)` Developer Edition
- **ODBC 驱动**：`Microsoft ODBC Driver 18 for SQL Server`（`18.7.1.1`，64 位/32 位）
- **Node.js / npm**：`v22.19.0` / `10.9.3`

## 2. 排查与处理过程记录（保留原始报错）

1. **ODBC 驱动补装**：执行前本机仅安装 `ODBC Driver 17`，通过 `winget install --id Microsoft.msodbcsql.18 -e` 安装 `Microsoft ODBC Driver 18 for SQL Server (18.7.1.1)`，随后 `pyodbc` 连接 `lpc:localhost` 通过。
2. **首次输入校验报错与根因排查**：
   - 首次执行 `.\.venv-dbt\Scripts\python.exe -X utf8 -m scripts.freeze_window_20261210 verify` 报错：`ValueError: Release implementation changed`。
   - 原因排查：本机旧克隆受全局 Git 配置 `core.autocrlf=true` 影响，273 个非 `data/` 跟踪文件（含 `warehouse/release_build.py`、`sql/004_release_schema.sql` 等）在索引中为 LF（`i/lf`）但工作区被检出为 CRLF（`w/crlf`）。
   - 修复方式（未手改任何文件内容）：在仓库内设置 `git config core.autocrlf false`，移除上述 273 个受影响工作区文件并用 `git checkout -- .` 从 Git 重新检出。
   - 重新执行 `freeze_window_20261210 verify` 结果：**通过**（`Frozen input hashes, source/date contracts and pinned Git revisions verified.`）。

## 3. 执行命令清单

```powershell
git rev-parse HEAD
git config core.autocrlf false
py -3.12 -m venv .venv-dbt
.\.venv-dbt\Scripts\python.exe -m pip install -r warehouse/requirements.lock.txt
.\.venv-dbt\Scripts\python.exe -X utf8 -m scripts.freeze_window_20261210 verify

$freezeDb = 'recruitment_dw_dev_zhongyang_freeze_20261210'
$freezeArgs = @('--database', $freezeDb, '--config', 'warehouse/reproduction_freeze_20261210.json')
.\.venv-dbt\Scripts\python.exe -X utf8 -m scripts.reproduce @freezeArgs
# 留存第一次 result.json 后同参数二次重跑
.\.venv-dbt\Scripts\python.exe -X utf8 -m scripts.reproduce @freezeArgs

npm.cmd --prefix dashboards/web ci
npm.cmd --prefix dashboards/web run build
.\.venv-dbt\Scripts\python.exe -X utf8 -m scripts.serve_web_dashboard --database $freezeDb --port 8766
Push-Location dashboards/web
node check-browser.mjs
Pop-Location
```

## 4. 两轮复现结果与对账

| 项目 | 首次重建（Run 1） | 二次幂等重跑（Run 2） | 冻结基准核对 |
| --- | --- | --- | --- |
| 运行编号 | `20261212T123434723426Z` | `20261212T124752173461Z` | — |
| 整体状态 | `passed` | `passed` | 通过 |
| 40 批 `load` 状态 | 全部 `loaded_trial` | 全部 `unchanged` | 幂等通过 |
| 40 批 `analysis` 状态 | 全部 `ready`（`build_id 1..40`） | 全部 `unchanged`（`build_id 1..40`） | 幂等通过 |
| `dbt build` 结果 | `PASS=59 WARN=0 ERROR=0` (22.92s) | `PASS=59 WARN=0 ERROR=0` (25.27s) | 59/59 全通过 |
| `release` 状态 | `ready`（`release_id=1`，10 个观察日） | `unchanged`（`release_id=1`） | 幂等通过 |
| `publication` 状态 | `published`（`sample -> 1`） | `unchanged`（`sample -> 1`） | 幂等通过 |

**四来源汇总核对（与冻结清单完全一致）**：

| 来源 | 岗位日观察 (`source_postings`) | 核心岗位 (`core_postings`) | 有效正文 (`body_denominator`) | 有效岗位技能对 (`posting_skill_pairs`) |
| --- | ---: | ---: | ---: | ---: |
| `tencent` | 6,988 | 6,197 | 6,197 | 20,125 |
| `netease` | 4,467 | 4,445 | 4,445 | 12,750 |
| `jd` | 1,616 | 1,612 | 1,612 | 1,767 |
| `meituan` | 27,898 | 3,676 | 3,676 | 7,941 |
| **合计** | **40,969** | **15,930** | **15,930** | **42,583** |

## 5. 本机 Web 看板核验结果

- 服务地址：`http://127.0.0.1:8766`（连接 `recruitment_dw_dev_zhongyang_freeze_20261210` 已发布样本 `release_id=1`）
- `dashboards/web/check-browser.mjs` 实测结果：**passed**（12/12 项全部通过，零控制台/页面报错）
- 冻结末日（`2026-12-10`）核对：观察数 `4,112`、核心岗位 `1,565`、有效技能对 `4,174`；北京×本科 `219` 岗、开发 `98` 岗（有效正文 `98`、Python/Java 任一 `50`、同时 `3`）；原文片段、官网链接与 64 位 SHA-256 校验通过。

## 6. 目录文件清单

- [result_run1.json](result_run1.json) — 首次全量重建 `reproduce` 结果
- [result_run2.json](result_run2.json) — 二次幂等重跑 `reproduce` 结果
- [dbt_run1.txt](dbt_run1.txt) — 首次运行 `dbt build` 完整日志（59/59 通过）
- [dbt_run2.txt](dbt_run2.txt) — 二次运行 `dbt build` 完整日志（59/59 通过）
- [browser.json](browser.json) — 本机 Web 看板 Edge 自动化核验结果
- [desktop.png](desktop.png)、[skills.png](skills.png)、[evidence.png](evidence.png)、[mobile.png](mobile.png) — 本机看板页面实测截图
