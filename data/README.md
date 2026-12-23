# 公开岗位批次与输入契约

[四来源清单](../warehouse/reproduction_freeze_20261210.json)固定腾讯、网易、京东、美团的有效观察日和输入批次。仓库还保留早期小米样本、失败尝试和历史批次。重建时按清单读取，直接扫描所有文件夹会重复计数。

## 采集范围

只采集官网允许访问的公开岗位。遇登录、验证码或 HTTP 401、403、418、429 等访问限制，立即暂停该来源并记录原因。不得收集应聘者信息、凭据或私人联系方式。复现已有样本无需联网采集。

## 批次结构

```text
data/tencent/<batch_id>/
├─ raw/                   原始响应，按请求分文件
├─ jobs.jsonl             规范数据，一行一条来源岗位
├─ manifest.json          范围、计数、文件哈希清单
├─ requests.jsonl         不含凭据的请求日志
├─ quality_issues.jsonl   异常、排除及冲突记录，无异常时为空
└─ README.md              自检、逐条抽检、待验收/验收结论
```

每次真实采集产生新 batch_id；失败后重新解析同一批原始数据，验收前可以修订 jobs 和清单并保留 Git 记录。已验收批次的数据文件不原地覆盖，修正须新建批次并填写 `supersedes_batch_id` 和原因；重新解析不伪装成新的观察时间。

## 文件规范

**岗位字段唯一正式定义在[岗位记录契约](../docs/reference/job-schema.md)**，不得自行改名。字段键全部存在；可选值缺失用 null。规范文件为 UTF-8（无 BOM），JSONL 不包在一个总数组里，末尾换行。ID 始终为字符串；地点为字符串数组；同批 `(source,source_job_id)` 唯一，跨日保留同岗观察。

`raw_refs` 每项固定为 `{"path":"raw/<文件名>","sha256":"<64位小写十六进制>"}`，路径相对**本批次目录**，统一 `/`，禁止绝对路径及 `..`。多个岗位共用同一列表文件时引用同一个文件，不复制响应。此处是格式占位说明，不得当真实数据提交。

| 文件 | 填写规则 |
| --- | --- |
| `raw/` | 以 `list_000001.json`、`detail_<安全文件名>.json` 等保存实际响应体字节；HTML 用 `.html`。文件名只用字母、数字、下划线、连字符；不要直接使用未经处理的源 ID。记录响应编码，不混入请求头和凭据 |
| `jobs.jsonl` | 完整岗位正文，按字段契约输出；观察时间带时区，推荐 UTC；`schema_version=1.0`，source、batch_id 与清单一致 |
| `requests.jsonl` | 每请求一行：request_id、requested_at、method、url、脱敏 params/body、http_status、business_success、response_path、encoding、elapsed_ms、attempt、error；不保存 Cookie、Authorization、Token 或登录态 |
| `quality_issues.jsonl` | 每问题一行：source_job_id（无法识别时 null）、rule、severity（info/warning/error）、action（exclude/review/retry/reject）、message、raw_refs。职责/学历冲突同时保留原值，不静默修正 |
| `manifest.json` | 模板所有键都保留；填真实起止时间、范围、页数、各项计数、代码 commit。`acceptance_status` 初始 pending；coverage 与验收是两个独立概念。raw_response_files 包含所有保存的响应数，分页按列表响应计 |
| `README.md` | 写运行命令、来源/访问限制、缺口、自检和至少 20 条逐条抽检（不足则全检），分开记录技术验收与人工复核 |

`manifest.files` 枚举本批次全部原始响应、jobs、requests、quality_issues，每项包含 `path`、`bytes`、`sha256`、`records`。JSONL 的 records 为非空行数；原始响应填 null。**排除 manifest 自身、README 和 .gitkeep**，避免自引用哈希及验收文字修改导致哈希变化。哈希计算保存后的文件字节；仓库 `.gitattributes` 对 data 禁用换行转换，保证 clone/pull 后字节不变，不要自行重新保存原始文件；含凭据或私人联系方式的响应不要直接公开，先停交并记录问题，处理方式需说明，不能改了响应还称其原样保存。

模板中的 null 表示待填写，不是合格结果。计数要解释：列表返回条数（含重复）、不同来源 ID 数、输出记录数、排除数、待复核/拒绝数、失败请求数。各去向按唯一 ID 核对；重复请求数另计，无法识别 ID 的失败另列，不能强行相加。
