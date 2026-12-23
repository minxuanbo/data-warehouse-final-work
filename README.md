# 岗位观察 · Job Market Warehouse

从腾讯、网易、京东、美团的公开招聘信息中，比较不同城市的岗位方向、技能组合与经验门槛。分析人员可以从看板上的一个数字，逐级查到对应岗位、任职原文和采集批次。

[本地运行](docs/quickstart.md) · [数据模型](docs/design/04_逻辑设计.md) · [看板操作](dashboards/web/README.md) · [SQL 示例](examples/job_skills.sql) · [数据质量](reports/verification/freeze_20261210/README.md)

![岗位观察的技能分析页。北京本科开发方向有 98 岗，Java 和 MySQL 同时出现于 18 岗。](docs/assets/skills.png)

## 北京的本科开发岗，需要一起学 Java 和 MySQL 吗？

以 2026 年 12 月 10 日的官网样本为例，先固定人群，再看技能，最后核对经验要求。

| 分析步骤 | 样本结果 | 如何使用 |
| --- | --- | --- |
| 选方向 | 北京、本科共 219 个核心岗。开发 98 岗，算法与 AI 85 岗，合计占 83.6% | 优先比较这两个方向的训练需求 |
| 配技能 | 98 个开发岗中，39 岗提到 Java，23 岗提到 MySQL，18 岗同时提到两者，占 18.4% | 可安排一次 Java 连接 MySQL 的联合实训。是否为硬性要求需逐岗查看原文 |
| 查门槛 | 41 岗归入“3 年以上”组，17 岗未注明经验，4 岗待确认 | 推荐给应届生前，单独核查年限与正文冲突 |

**为什么分母是 98？** 其中 20 岗有有效正文，但没有命中技能词典。若直接内连接技能表，这些岗位会被丢掉，组合覆盖率就会从 18.4% 虚高到 23.1%。[查看案例明细](reports/analysis/business_cases_freeze_20261210/案例说明.md)

## 数据如何进入看板

```mermaid
flowchart LR
    A[官网 JSON] --> B[Python 采集与校验]
    B --> C[ODS 原始记录]
    C --> D[DWD 岗位日快照]
    M[DIM 共享维度] --> D
    D --> E[DWS 主题汇总]
    E --> F[ADS 分析指标]
    F --> G[React + ECharts]
```

- **多值去重**　SQL Server 按发布版本、观察日、来源岗位保存日快照。城市与技能各有一张桥表。一个岗位关联两座城市和三项技能，直接连接产生六行，筛选后仍只计一岗。
- **可追溯发布**　用 Git 修订和 SHA-256 固定批次与规则。dbt 构建汇总和指标，检查主键、关联和分母。候选版本与已发布样本分开，原文和图表使用同一版本。
- **覆盖限制**　2026 年 11 月 30 日至 12 月 10 日有 10 个四来源观察日，共 40 批、40,969 条岗位日记录。同一岗位跨日会重复观察。只有 7 批满足完整覆盖条件，没有一天四家同时完整，因此不计算市场增减。12 月 4 日缺少有效京东批次，当天其他三家的记录仅保留在历史层。

## 本地运行

使用 Windows、Git 完整历史、Python 3.12、SQL Server、ODBC Driver 18 和 Node.js 22.12+ 或 24。仓库已包含复现输入，无需再次访问招聘网站。

在仓库根目录用 PowerShell 执行以下命令。请使用独立开发库，重建流程会写入该库并设置其 `sample` 指针。

```powershell
py -3.12 -m venv .venv-dbt
$py = '.\.venv-dbt\Scripts\python.exe'
& $py -m pip install -r warehouse/requirements.lock.txt
& $py -X utf8 -m scripts.freeze_window_20261210 verify
$db = 'recruitment_dw_dev_job_market'
& $py -X utf8 -m scripts.reproduce --database $db --config warehouse/reproduction_freeze_20261210.json
npm.cmd --prefix dashboards/web ci
npm.cmd --prefix dashboards/web run build
& $py -X utf8 -m scripts.serve_web_dashboard --database $db
```

打开 [本机看板](http://127.0.0.1:8766/)，选择「已发布」和观察日 `2026-12-10`。详细环境配置、重跑与排错见[复现指南](docs/quickstart.md)。

## 代码与验证

| 入口 | 内容 |
| --- | --- |
| [collectors](collectors/) · [data](data/README.md) | 官网适配器、原始响应、字段契约与批次清单 |
| [etl/skills](etl/skills/) · [warehouse](warehouse/) · [sql](sql/) | 技能抽取、内容历史、维度建模与发布控制 |
| [dbt](dbt/) · [tests](tests/) | 汇总模型、数据质量检查与回归测试 |
| [Web 看板](dashboards/web/) · [本机服务](scripts/serve_web_dashboard.py) | 地区交叉表、技能热力图、门槛筛选与原文查询 |
| [设计文档](docs/design/README.md) · [对象字典](docs/reference/仓内对象字典.md) | 逻辑模型、物理设计、字段和指标定义 |
| [跨机重建](reports/verification/cross_machine_zhongyang_20261212/README.md) · [恢复与对账](reports/verification/freeze_20261210_recovery_20261213/README.md) | 独立环境重跑、备份恢复、业务查询和看板核验 |
