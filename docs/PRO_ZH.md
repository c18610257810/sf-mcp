# SF-MCP Pro 0.6.0 使用指南

这是基于 linglong06/sf-mcp 提交 585f40f 的增强版。沿用原服务名 sf-mcp，保留原版 101 个工具，新增 11 个只读工具，并为两个原有查询增加计划编号。下文的 Codex 示例使用本地 stdio，SF_ALLOW_WRITE=false，不开放 HTTP 服务。仓库不保存租户密码。

## 在 Codex 中直接提问

- 列出当前租户能看到的绩效和发展计划编号，检查哪些工具预设的实体名没有出现在服务目录中。
- 整理 Position、EmpJob 和 FOCompany 的字段字典，列出主键、API 必填项、字段标签和下拉列表。按页取完，单列未能读取的对象。
- 识别租户中所有本地化对象，按国家和地区汇总字段总数、API 必填数和下拉列表数。单列目录未列出和元数据无法读取的情况。
- 对比全部可见的 PerGlobalInfo 国家版本，把字段定义相同的国家归为一组，标出字段缺失、标签不同和下拉列表不同的情况。
- 对照项目国家清单核查两个环境中的本地化配置，保留两边可见范围不同的对象，按页取完结果。
- 列出 Position 的关联对象、导航字段和关联数量关系。单列无法确定目标的关联。
- 按人员编号检查我提供的脱敏记录有没有生效日期断档或重叠，给出行号和天数。

## 全球项目的使用方式

1. **确定范围。** 调用 `list_supported_countries` 快速查看目录，或调用 `get_localization_matrix` 读取字段统计。默认覆盖当前账号可见且能够自动识别的所有国家和地区。项目分批实施时，可以通过 `countries` 传入任意一批两位或三位代码，自动去重，不需要按国家开发工具。两个工具均支持 `include_all_iso=true`，可保留 ISO 代码库中没有匹配实体的国家和地区。该选项和项目名单二选一。
2. **选择对象。** `country_counts` 的键是租户发现的对象前缀。矩阵的 `families` 可以指定多个前缀，字段对比及字典的 `family` 每次指定一个前缀。对象前缀区分大小写。省略 `countries` 时，该对象在目录中的可见国家版本会自动纳入，免去手工拼接实体名。字段对比至少需要两个可读取的版本。只有一个版本时可用字典查看。
3. **阅读差异。** `layout=summary` 查看每个字段的分布和差异项，`layout=grouped` 按相同定义归组，`layout=matrix` 查看各国明细。默认自动选择，超过 10 个可读版本时使用分组。工具先对完整范围计算差异，再按字段返回结果。宽表可能提前分页，请按 `next_skip` 继续。设置 `differences_only=false` 可同时查看相同字段。
4. **核对例外。** `not_listed` 表示目录中未找到对应后缀，`unavailable` 或行内 `error` 表示该版本无法解析。前者可能使用全球通用对象，后者不计入字段缺失。目录按名称推断，不能直接认定国家是否上线或已满足法规。通用字段即使编号相同，业务含义也可能不同。

自动发现依据 [pycountry](https://pypi.org/project/pycountry/) 的 ISO 3166-1 代码和实体末尾的三位大写字母。前缀以大写字母结尾时，自动识别会跳过边界不清的名称，可通过精确前缀指定。对于租户自定义的三字母后缀，可在只读查询中显式传入。未带后缀的通用实体请用实体名查询。原有按国家抽样的业务数据工具仍需明确指定国家，全球盘点不会自动抽取员工记录。

### 写入边界

个人信息、工时及支付明细的国家预览统一使用大写 ISO 三位代码，每次只处理一个代码。预览只在本地构造请求。若日后显式开启写入并提交，工具还会校验该实体是否出现在当前账号可见的目录中，缺失或无法核实时停止。默认写入开关保持关闭。

## 工具与边界

在线工具沿用原来的 instance、data_center、environment、auth_user_id 和 auth_password 参数。跨环境比较需另给一套 target_ 前缀的参数。请勿将密码写入代码、配置文件或示例。分页结果的 next_skip 为 null 时表示本次查询完成，否则将该值作为下一次的 skip，其他参数不变。每页最多 100 行。

| 工具 | 使用方式 | 结果含义 |
|---|---|---|
| get_tenant_overview | 只需租户参数 | 实体数量、cust_ 前缀统计、国家实体分布和编号计划 |
| check_tool_compatibility | 只需租户参数 | 对照源码中固定的实体路径与服务目录。动态查询和函数导入不在检查范围，候选名称仍需确认 |
| export_data_dictionary | 指定 1–20 个实体，或按 family 自动展开国家版本。view 可选 all、keys、required、scalar、navigation、picklists、custom，search 匹配字段名和标签 | 返回可分页的结构化字段清单。custom 按前缀筛选，不直接生成文件 |
| get_entity_relationships | entities 传入 1–20 个实体 | 导航属性、目标类型和多重性。unresolved 表示无法确认目标的数量 |
| list_supported_countries | 可按 countries 和 families 筛选，或选择 include_all_iso | 返回各国实体映射、每类对象覆盖数和未匹配的国家代码 |
| get_localization_matrix | 默认盘点全部可识别的本地化实体，按国家分页 | 每类对象的普通属性、API 必填、必填性未知及下拉列表数量 |
| compare_country_fields | family 默认为 PerGlobalInfo，countries 可省略 | 比较普通属性的技术名、标签、类型、API 必填性、长度、下拉列表及主键标记 |
| compare_tenant_configuration | 指定源和目标租户，再选 entities 或 family | 使用 family 时默认按两端发现的国家版本并集进行比较。complete 为 false 时请核对 unavailable。没有发现差异且元数据不全时 identical 为 null |
| validate_import_data | entity、rows、可选 key_fields 和 required_fields。每批最多 500 条完整记录 | 按元数据预检缺失、重复、未知列、长度及常见类型。仅向 SAP 请求元数据，不上传待检行。无法替代业务规则或实际导入验证 |
| profile_data_quality | entity、fields、可选 key_fields。最多 30 个普通属性，sample_size 默认 50、上限 200 | **会读取业务记录**。仅在获得授权时使用。统计首批记录中的缺失和重复，单列未返回的字段，不能外推全量 |
| check_effective_date_gaps | 离线工具。rows、key_fields 和可选 start_field、end_field | 起止日期均含当日，YYYY-MM-DD，需有结束日期列，留空表示长期有效。同日多序列应先合并。结果行号从 1 开始 |

导入预检及生效日期检查最多展示前 100 项问题，统计包含全部问题。请使用脱敏数据。API 必填判断依据为 sap:required 或 Nullable，不能据此推断页面必填、业务规则、MDF 对象定义或法律要求。服务目录可见性也不能证明读写权限。元数据可能来自原版缓存，刚发生配置变更时可用原版 clear_cache 按实例刷新。

### 编号计划

先用 get_tenant_overview 查看 plans，再将确认的 plan_id 传给 get_goal_summary 或 get_development_plans。编号模式按元数据选择字段，省略 status，返回原始状态标签或状态值。它不假定状态编码或加权完成率。省略 plan_id 时沿用原版默认路径。该类查询会读取业务数据。

### 离线检查示例

调用 check_effective_date_gaps，预期结果为第 2 行之前缺少 2 天。

```json
{
  "key_fields": ["code"],
  "rows": [
    {"code": "DEMO", "startDate": "2026-01-01", "endDate": "2026-01-31"},
    {"code": "DEMO", "startDate": "2026-02-03", "endDate": ""}
  ]
}
```

## 安装与验证

在 macOS 或 Linux 上准备 Python 3.10 及以上版本和 uv。运行下列命令安装依赖、执行自动化测试并检查 MCP 工具注册情况。测试使用模拟数据，不需要租户密码。

```sh
git clone https://github.com/c18610257810/sf-mcp.git
cd sf-mcp
uv sync --locked
uv run --locked python -m pytest -q
uv run --locked python scripts/check_pro.py
```

如需验证真实租户的元数据，可在检查命令后附加 `--instance`、`--dc`、`--env` 和 `--user` 参数。请在终端的隐藏输入提示下输入密码。脚本仅读取服务目录和元数据，使用同一租户自比，并以合成记录检查导入预检功能。

在仓库根目录执行以下命令，将本地服务注册到 Codex。若存在同名服务，此操作会更新其启动路径。可先运行 `codex mcp get sf-mcp` 核对原设置。

```sh
codex mcp add sf-mcp --env SF_ALLOW_WRITE=false --env PORT= -- "$PWD/.venv/bin/python" "$PWD/main.py"
```

重启客户端后即可加载工具。服务使用标准输入输出，默认关闭业务写入。
