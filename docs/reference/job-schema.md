# 岗位记录契约 v1.0

每条 `jobs.jsonl` 记录描述一个来源岗位在该批次的观察结果。目录结构和文件校验见[批次规范](../../data/README.md)。

字段名固定为英文；所有记录必须包含下列键，源未提供的可选值填 JSON `null`，不要用 0、空字符串或“无”代替。

| 字段 | 类型与要求 |
| --- | --- |
| `schema_version` | 字符串，固定 `1.0`；变更必须登记版本 |
| `source` | 字符串，例如 `tencent`、`netease` |
| `source_job_id` | 字符串；不得将长 ID 转为浮点数 |
| `batch_id` | 字符串，固定 `<source>_<UTC时间戳>_<8位随机后缀>`，由初始化工具生成，同一来源每次运行唯一 |
| `observed_at` | 采集时间，ISO 8601，必须包含时区；统一建议使用 UTC |
| `source_url` | 岗位网页或可定位该岗位的公开接口 URL |
| `title_raw` | 原始岗位名称，必填 |
| `company_raw` | 原始企业名或可确认的来源企业名，必填；不猜法律主体 |
| `locations_raw` | 字符串数组或 null；保留多个地点，不拆成重复岗位 |
| `category_raw` | 来源岗位类别，可空 |
| `education_raw` | 来源结构化学历，可空；正文学历另由 ETL 提取 |
| `experience_raw` | 来源结构化经验，可空 |
| `description_raw` | 岗位职责或综合描述，可空 |
| `requirements_raw` | 任职要求，可空；与职责至少一项应有实质内容 |
| `employment_type_raw` | 社招/实习/校招等原始值或代码，可空，不擅自译码 |
| `salary_raw` | 原始薪资文字，可空；此阶段不补造数字薪资 |
| `headcount_raw` | 来源招聘人数的原始文本，可空；不默认 1 |
| `source_published_at_raw` | 原始发布时间，可空 |
| `source_updated_at_raw` | 原始更新时间，可空；不代替发布时间 |
| `raw_refs` | 数组，必填且非空；每项固定为 `path`、`sha256`；path 相对本批次目录，以 `raw/` 开头；列表和详情均参与解析时分别列出 |
| `parser_version` | 解析器版本或代码 commit，必填 |

除 `locations_raw` 和 `raw_refs` 为数组外，其余字段均为字符串或允许的 null；必填身份字段不可 null/空串。源招聘类型代码、人数等若为数值，转为其原值的字符串，不擅自译码；原始响应保留原类型。`source_job_id` 最长 200 字符，超长不得截断，登记问题后修订契约。

每批内 `(source, source_job_id)` 唯一；重复请求的原始响应可保留，但规范化文件不重复写同一岗位。跨批次同一岗位必须保留，供快照分析。字段缺失、正文冲突和解析失败另写 `quality_issues.jsonl`，注明来源 ID、规则、原因、原始文件引用；不能偷偷修正或删除。
