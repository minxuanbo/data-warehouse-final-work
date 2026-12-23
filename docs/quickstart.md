# 从存档批次重建岗位观察

目标是在独立的 SQL Server 开发库里重建四来源样本，并在本机启动只读看板。依赖安装后，复现过程直接读取仓库里的批次，无须启动爬虫或 Windows 定时任务。

## 1. 获取完整历史

在 GitHub 仓库页面选择 **Code → HTTPS**，复制克隆地址。在 PowerShell 中执行以下命令，按提示粘贴地址。固定修订校验需要完整 Git 历史，请保留 `.git` 目录。

```powershell
$repo = Read-Host 'Repository HTTPS URL'
git clone -c core.autocrlf=false $repo job-market-warehouse
Set-Location job-market-warehouse
git rev-parse HEAD
```

## 2. 先验证输入

准备 Windows、Python 3.12、SQL Server、Microsoft ODBC Driver 18 for SQL Server、Node.js 22.12+ 或 24。默认使用本机 SQL Server 实例和 Windows 集成身份。命名实例可在当前终端设置 `$env:DW_SERVER = 'localhost\SQLEXPRESS'`，按自己的实例名调整。首次运行需要创建专用开发库的权限。

```powershell
py -3.12 -m venv .venv-dbt
$py = '.\.venv-dbt\Scripts\python.exe'
& $py -m pip install -r warehouse/requirements.lock.txt
& $py -X utf8 -m scripts.freeze_window_20261210 verify
```

[版本清单](../warehouse/reproduction_freeze_20261210.json)锁定 40 批输入、加工规则、来源集合与预期计数。验证失败时先检查完整历史、换行设置和本地文件差异。保留错误记录，切勿手改清单中的哈希。

## 3. 写入独立库

```powershell
$db = 'recruitment_dw_dev_job_market'
$opts = @('--database', $db, '--config', 'warehouse/reproduction_freeze_20261210.json')
& $py -X utf8 -m scripts.reproduce @opts
```

脚本写入指定开发库，构建分层模型并设置该库的 `sample` 发布指针。请选用未被其他项目占用的 `recruitment_dw_dev_` 前缀库名。省略 `--config` 会选用旧的回归样本。

检查 `.local/reproduction/<库名>/result.json` 中的 `status`、各来源计数和发布版本。首次成功后可先保存结果，再用相同参数重跑，核查不会重复累计。各环境的版本编号可以不同。

| 检查项 | 四来源样本的预期值 |
| --- | ---: |
| 观察日 / 批次 | 10 / 40 |
| 岗位日 | 40,969 |
| 核心岗位日 / 有效正文 | 15,930 / 15,930 |
| 岗位日与技能的关系数 | 42,583 |
| 可用于计算变化的相邻完整日对 | 0 |

## 4. 启动与复核

```powershell
npm.cmd --prefix dashboards/web ci
npm.cmd --prefix dashboards/web run build
& $py -X utf8 -m scripts.serve_web_dashboard --database $db --port 8766
```

浏览器访问 [127.0.0.1:8766](http://127.0.0.1:8766/)。保留终端运行，按 Ctrl+C 停止。后续只需启动服务并传入同一数据库名。前端代码或依赖变化后再重新构建。

在「已发布」选择 2026-12-10。先筛选北京、本科，核对 219 个核心岗。再选开发方向，在「技能与组合」选 Java、MySQL 和「同时命中」，预期 18 / 98。打开岗位核实任职原文。详情见[看板说明](../dashboards/web/README.md)。

在 SSMS 连接**同一个复现库**，运行[只读示例](../examples/job_skills.sql)。第一组结果应为 1,565 个核心岗、4,966 个连接行、1,565 个岗位日、17 个恰好关联两城三项技能的岗位。第二组为 98 个有效岗位、20 个零命中、39 个 Java、23 个 MySQL、18 个交集。

## 5. 回归测试

在仓库根目录运行。历史测试夹具从固定 Git 修订导出，缺少相应对象时准备脚本会尝试从 origin 获取。

```powershell
& $py -X utf8 -m scripts.prepare_test_inputs
& $py -X utf8 -m unittest discover -s tests
```

[跨机复现记录](../reports/verification/cross_machine_zhongyang_20261212/README.md)和[独立 SQL 对账](../reports/verification/freeze_20261210_recovery_20261213/README.md)提供参考结果。历史小批、含小米的旧版本和本次四来源样本各自独立，不能拼接成趋势。
