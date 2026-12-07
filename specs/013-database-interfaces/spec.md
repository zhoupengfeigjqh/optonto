# Feature Specification: 数据库接口（按表生成 MCP 工具）

**Feature Branch**: `013-database-interfaces`

**Created**: 2026-12-06

**Status**: Draft

**Input**: User description:

> 后续不需要 business-backend；在数据库配置这里，加一个“创建接口”的功能：选择接口类型（增删改查），
> 然后把接口包装成 MCP 接口，集成到 business-mcp 服务里（重启即生效），其他功能不变。
> tools.yaml 不再使用；business-backend 下线。SQL 创建接口这里仅内部开发使用。
> 创建后要能优雅查看已创建的接口；接口必须带 inputSchema / outputSchema，供本体行为做字段映射。

## User Scenarios & Testing *(mandatory)*

### User Story 1 - 由表创建接口（Priority: P1）

管理员在「数据引擎 → 数据库配置」中对一张已保存的连接点「创建接口」。弹窗里选择一张表，
勾选要生成的操作（查 / 增 / 改 / 删），在每个操作下确认入参列与返回列，预览生成的
`inputSchema` / `outputSchema` 后确认。系统把接口定义写入 `.data/business_interfaces/interfaces.yaml`
并重启 business-mcp，使其通过 MCP `tools/list` 对外暴露。

**Why this priority**：这是整条链路的起点。没有接口定义，映射、连接测试、运行期调用都无从谈起；
完成后即使不继续做其余故事，也已有可用价值（可以直接用 Claude/Cursor 等外部 MCP 客户端调用）。

**Independent Test**：对 `onto_material` 的 `purchase_record` 表生成「查 + 增」两个接口，重启后
访问 business-mcp `/tools` 能看到两个工具，`inputSchema` 的列与勾选一致、`outputSchema` 为
`data.result` 数组；用一个真实参数调用查询工具能返回数据。

**Acceptance Scenarios**：

1. **Given** 已存在可连通的 MySQL 连接，**When** 打开「创建接口」并选择表，**Then** 弹窗列出该表全部列（名称、类型、是否可空、是否主键、是否自增、注释）。
2. **Given** 已选表，**When** 勾选「查」并确认参数，**Then** 预览显示 `query_<表名>` 的 `inputSchema`（过滤列全部可选 + `limit`/`offset`）与 `outputSchema`（`data.result` 数组）。
3. **Given** 已选表且该表有主键，**When** 勾选「改」「删」，**Then** 主键列被锁定为必填；「改」的其余列可选，「删」只保留主键且不可增删。
4. **Given** 该表没有主键，**When** 尝试勾选「改」或「删」，**Then** 选项禁用并说明原因（无法安全定位行）。
5. **Given** 该表是视图，**When** 选择操作，**Then** 只允许「查」。
6. **Given** 用户取消勾选某些列，**When** 确认生成，**Then** 这些列不出现在 `inputSchema` / `outputSchema` 中。
7. **Given** 生成成功，**Then** 提示“已生成 N 个接口，business-mcp 已重启”，并展示服务当前状态。
8. **Given** 重启失败（容器不存在 / 配置非法 / 就绪超时），**Then** 接口文件保留、提示可读原因与查看日志的指引，不回滚已写文件。
9. **Given** 同一连接下已存在同名工具，**When** 再次生成，**Then** 预览阶段即提示冲突，确认后覆盖并注明“已更新”。

---

### User Story 2 - 查看与管理已创建接口（Priority: P1）

管理员在连接卡片上看到接口数量，点「查看接口」打开管理弹窗：左侧是接口列表（操作徽标 + 工具名 +
表名，可搜索），右侧是选中接口的完整定义与 schema；可删除接口、重新生成（同步表结构），
并可直接新建。

**Why this priority**：只能创建、不能查看等于黑盒。接口会随表增长，且删除/重建是常态操作，
没有管理入口就只能手工改文件，无法交付。

**Independent Test**：创建 3 个接口后，卡片显示“接口：3 个（查 2 / 增 1）”；打开弹窗逐条核对
工具名、表、操作、schema 与文件一致；删除其中一个后列表与卡片计数同步减少，服务重启成功。

**Acceptance Scenarios**：

1. **Given** 某连接下有接口，**When** 查看卡片，**Then** 展示接口总数与按操作分类计数（查/增/改/删）。
2. **Given** 打开「查看接口」，**Then** 左侧列表按「操作 + 工具名」展示，支持按工具名/表名搜索；右侧默认展示第一个接口详情。
3. **Given** 选中某接口，**Then** 右侧展示所属连接、表、操作、入参列、返回列、`inputSchema`/`outputSchema`（只读 JSON）、创建/更新时间。
4. **Given** 点击「删除接口」，**Then** 二次确认（含工具名与“外部客户端可能正在调用”提示），确认后移除并重启服务。
5. **Given** 点击「重新生成」，**Then** 按当前表结构重算 schema 并覆盖同名工具，保留原工具名与描述。
6. **Given** 该连接下没有接口，**Then** 弹窗给空态说明与「创建接口」入口，而不是空白面板。
7. **Given** 接口列表读取失败，**Then** 展示错误原因与「重试」，页面其余部分可用。
8. **Given** 只想确认有没有接口，**When** 打开弹窗但未做任何操作就关闭，**Then** 不产生任何写入、不触发重启。

---

### User Story 3 - 映射与运行期打通（Priority: P1）

接口生成后，管理员在「API映射」页把本体行为映射到该工具：连接测试成功 → 选择工具 →
输入/输出映射下拉中出现接口声明的字段；运行期行为调用经 business-mcp 落到 MySQL，
返回统一信封。

**Why this priority**：接口的价值在映射与执行。若 schema 不符合平台约定（信封混入、类型错误、
查询数组未放 `result`），接口等于白建，因此这条与 US1 同等重要。

**Independent Test**：某行为映射到 `query_purchase_record`，配置一条输入映射与输出映射；
在「连接测试」中真实调用返回 `data.result` 数据；行为执行返回映射后的本体结构。

**Acceptance Scenarios**：

1. **Given** 接口已生效，**When** 在目标接口设置里点连接测试，**Then** 工具下拉出现该工具，输入/输出结构双栏可预览。
2. **Given** 打开输入映射，**Then** 右侧目标字段来自接口 `inputSchema`，不含 `success`/`data`/`error` 等信封字段。
3. **Given** 打开输出映射，**Then** 右侧目标字段来自接口 `dataSchema`（查询类为 `result[*].xxx`）。
4. **Given** 运行期调用，**Then** business-mcp 返回 `{success,data,error}`，执行器剥壳后只映射 `data`，行为出口仍为统一信封。
5. **Given** 数据库不可达或超时，**Then** 工具返回 MCP `isError`（可重试），不返回“看起来成功”的空结果。
6. **Given** 唯一键冲突等业务拒绝，**Then** 返回 `success=false` + `error{code,message}`（不重试）。
7. **Given** 查询命中大量行，**Then** 返回行数不超过上限（500），且明确告知是否被截断。

---

### User Story 4 - 表结构变更与接口维护（Priority: P2）

表新增列、改类型或删除列后，管理员能重新生成接口使 schema 同步；接口不会因表结构变化而静默错位。

**Why this priority**：数据库演进而接口不更新会造成“调用报错但没人知道原因”，属于长期维护成本；
但它不阻塞首次交付，故列 P2。

**Independent Test**：给表加一列后点「重新生成」，新列出现在预览中（默认勾选），确认后
`/tools` 的 `inputSchema` 含新列；删除该列后重新生成，系统报错并指出缺失列，不写入损坏声明。

**Acceptance Scenarios**：

1. **Given** 表新增一列，**When** 打开「重新生成」，**Then** 新列出现在可勾选列表中（默认勾选），确认后 schema 更新。
2. **Given** 接口引用的列已被删除，**When** 生成/重新生成，**Then** 报错并指出缺失列，不写入损坏声明。
3. **Given** 接口引用的表被删除，**When** 查看接口，**Then** 详情标注“表已不存在”，提供删除入口。

---

### User Story 5 - 自定义 SQL 查询接口（Priority: P2）

管理员在「创建接口」里把查询模式从「单表」切到「自定义 SQL」：勾选本次要用的表（作为可用范围与白名单），
手写一条 `SELECT`（可含 JOIN / 聚合 / 分组），用 `:name` 声明参数并逐个补类型与描述，
点「探测输出」得到结果列，确认 `inputSchema` / `outputSchema` 后保存并重启。

**Why this priority**：单表无法表达跨表与聚合；补上它，查询能力才完整。但它引入“执行用户 SQL”的安全面，
必须独立于单表模式受控上线，故低于 P1 的三条主线。

**Independent Test**：写一条 `purchase_record JOIN inventory` 的汇总 SQL（带 `:startDate` 参数），
生成接口后用 `startDate=2026-12-01` 调用，返回 `data.result` 聚合行；把 SQL 改成 `DELETE ...` 或引用未勾选的表，保存被拒绝。

**Acceptance Scenarios**：

1. **Given** 已选连接，**When** 切换到「自定义 SQL」，**Then** 弹窗提供表多选、SQL 编辑器、参数区、探测按钮与双栏 schema 预览。
2. **Given** 勾选了 `purchase_record`、`inventory`，**When** 输入只引用这两张表的 `JOIN` 查询，**Then** 校验通过。
3. **Given** SQL 引用未勾选的表，**When** 校验，**Then** 拒绝并指出越界表名。
4. **Given** SQL 含 `INSERT/UPDATE/DELETE/DDL`、多语句、`INTO OUTFILE`、`LOAD_FILE`、`SLEEP/BENCHMARK` 或注释绕过，**When** 校验，**Then** 拒绝并给出具体原因。
5. **Given** SQL 中使用 `:startDate`、`:keyword`，**When** 点「解析参数」，**Then** 生成参数条目（名称预填，类型/必填/描述待补），未补类型不允许保存。
6. **Given** 参数已声明并提供示例值，**When** 点「探测输出」，**Then** 返回列名与类型并生成 `outputSchema`；未提供示例值时提示补充；探测失败可手工声明列（名称 + 类型），列清单不得为空。
7. **Given** 保存成功，**Then** 工具名由用户填写（默认 `query_custom`，可改，全局唯一），重启后 `/tools` 可见，映射页可正常选字段。
8. **Given** 运行期查询返回超过 500 行，**Then** 按上限返回并记录截断日志，不返回全量。
9. **Given** 该连接未开启「允许自定义 SQL」，**When** 切换模式，**Then** 入口禁用并提示原因。

---

### User Story 6 - 自然语言生成 SQL（Priority: P3）

管理员在自定义 SQL 编辑器里点「AI 生成」，输入自然语言描述；系统把本次勾选表的 schema 作为 system prompt，
调用模型生成一条 SQL 填入编辑器；生成结果**必须**通过与手写 SQL 相同的校验管线后才允许保存。

**Why this priority**：降低写 SQL 的门槛，但它是纯增量能力，手写路径已能满足需求；且依赖模型可用性，
放在 P3 可避免阻塞主线。

**Independent Test**：选择两张表，输入“按原材料汇总本月采购量”，生成 SQL 含 `GROUP BY`、只引用选中表、
参数用 `:name`；把生成结果人为改成含 `DROP` 后点保存，被拒绝。

**Acceptance Scenarios**：

1. **Given** 已勾选表并填写描述，**When** 点「AI 生成」，**Then** 生成 SQL 填入编辑器且可编辑，不自动保存。
2. **Given** 生成结果引用未勾选表或含写操作，**When** 校验，**Then** 拒绝，并把错误回喂模型重试一次；仍失败则提示手写。
3. **Given** 未配置模型 API Key，**When** 点「AI 生成」，**Then** 明确提示“未配置模型”，不得返回伪造 SQL。
4. **Given** 模型超时（>30s），**When** 生成，**Then** 中断并提示可手写，编辑器内已有内容不丢。
5. **Given** 生成成功，**Then** 编辑器中 SQL 未经用户确认不得写入配置文件。

---

### Edge Cases

- **表无主键**：禁止生成「改」「删」，仅允许「查」「增」；「增」若存在自增列则允许，否则主键必须手工填写。
- **表为视图**：仅允许「查」，其余操作禁用并说明原因。
- **表无任何列**（极端/损坏）：生成时报错，提示“表结构读取为空”。
- **列名含反引号/空格/中文**：允许，标识符必须反引号转义；生成时不得拼接进值的位置。
- **同时有 `created_at` 自动时间戳列**：默认可写但非必填；若数据库拒绝显式写入，由调用方错误暴露为业务失败。
- **同名工具跨连接冲突**：工具名全局唯一，冲突时必须提示并建议加连接前缀。
- **接口文件被手工改坏**：business-mcp 启动失败并打印具体条目；不得静默跳过。
- **接口文件被清空**：服务正常启动，工具清单为空。
- **重启过程中有外部客户端正在调用**：返回 `isError`（连接中断），客户端可重试；系统不保证零中断。
- **连接改名/删除**：改名时级联更新接口里的 `connection`；删除时二次确认后级联删除该连接的全部接口。
- **数据库密码轮换**：接口引用连接名，无需重建接口；重启后生效。
- **查询结果包含 NULL**：递归剔除 NULL 字段（与现有 business-mcp 口径一致）。
- **decimal 精度**：以字符串返回，避免浮点丢精度；映射侧类型按 string 处理。
- **生成时数据库不可达**：报错并提示检查连接；不生成半成品文件。
- **自定义 SQL：多语句**（`SELECT 1; DROP TABLE x`）：整条拒绝，不做“取第一条”。
- **自定义 SQL：注释绕过**（`/*!50000 DROP*/`）：剥离注释后再判定，命中黑名单即拒绝。
- **自定义 SQL：CTE / UNION**：允许（仍属单条 SELECT），但 `UNION` 需能正确包裹探测。
- **自定义 SQL：无参数**：允许，`inputSchema` 为空对象。
- **自定义 SQL：参数出现在字符串常量里**（`':x'`）：不算参数，需提示用户改用命名参数。
- **自定义 SQL：探测失败**（缺参数、权限不足）：允许手工声明输出列；列清单为空则不允许保存。
- **自定义 SQL：查询含 `SLEEP`/`BENCHMARK`/`LOAD_FILE`**：拒绝。
- **自定义 SQL：超大结果集**：外层强制上限 500，超时 60s 中断。
- **自定义 SQL：连接未开启允许开关**：模式入口禁用，提示联系管理员。

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001** 数据库配置页必须提供「创建接口」入口，连接不可连通时不得进入参数选择（或进入后立即给出可读失败）。
- **FR-002** 创建弹窗必须支持：选表、选操作（增/删/改/查，多选）、逐操作选择入参列与返回列、schema 预览。
- **FR-003** 生成规则必须为：
  - 查询 `query_<table>`：过滤列全部可选，追加 `limit`（默认 100、上限 500）与 `offset`，返回 `data.result` 数组；
  - 新增 `create_<table>`：非自增列参与，非空且无默认值的列必填；返回列非空时回读 `data.result`（0/1 行），返回列为空时返回 `data.affected_rows`；
  - 修改 `update_<table>`：主键必填、可改列可选；返回 `data.affected_rows`；
  - 删除 `delete_<table>`：仅主键必填；返回 `data.affected_rows`。
- **FR-004** 工具名默认按 `op_<table>` 生成，创建时允许修改，用于兼容存量映射；全局唯一。
- **FR-005** `outputSchema` 只描述 `data`，不得包含 `success`/`data`/`error` 包装；查询类数组必须放 `data.result`。
- **FR-006** 类型映射必须为：`varchar/char/text` → `string`（带 `maxLength`）、整型 → `integer`、
  `tinyint(1)` → `boolean`、`decimal/numeric` → `string`（保精度）、`float/double` → `number`、
  日期时间 → `string`（带 `format`）、`enum` → `string` + `enum`、`json` → `object`。
- **FR-007** 接口定义落盘 `.data/business_interfaces/interfaces.yaml`，原子写入；同名覆盖前必须提示。
- **FR-008** 生成/删除后必须重启 business-mcp，并等待 `/health` 可用；失败时返回可读原因与服务现状。
- **FR-009** 卡片必须展示接口总数与按操作计数（计数必须由**一次汇总请求**获取，不得按连接逐个请求）；提供「查看接口」弹窗（列表 + 详情 + 删除 + 重新生成 + 新建）。
- **FR-010** 查看接口必须是只读操作，不得触发服务重启或写文件。
- **FR-011** 连接改名时级联更新接口 `connection` 字段；连接删除时级联删除其接口，并在删除确认中说明。
- **FR-012** business-mcp 在接口文件缺失或为空时必须正常启动（空工具清单），不得因空配置崩溃。
- **FR-013** 必须删除 `business-backend` 与 `tools.yaml`；business-mcp 不再保留 REST 执行分支与 `httpx` 依赖。
  删除必须在新接口建好且存量映射验证通过后执行，此前双轨并存（避免映射空窗）。
- **FR-014** 写操作接口的描述必须标注“破坏性”，生成时二次确认；系统不提供调用级鉴权。
- **FR-015** 查询单次返回行数上限 500；超限时按上限返回并在日志记录，不得返回全表。
- **FR-016** 所有标识符必须来自 `information_schema` 白名单并反引号转义；所有值必须参数化，禁止字符串拼接。
- **FR-017** 失败必须三分：不可达/超时 → `isError`；业务拒绝 → `success=false` + `error`；配置错误 → 启动失败。
- **FR-018** 接口定义读取失败（损坏）必须报错，不得静默按空清单处理；文件缺失则按空清单。
- **FR-019** 接口详情必须记录并展示生成时间；「重新生成」后更新时间刷新。
- **FR-020** 接口定义文件允许人工编辑；下次重启生效，平台不得在读取时覆盖用户手改内容。
- **FR-021** 表结构变更后必须支持「重新生成」：按当前表结构重算 schema，保留工具名与描述；缺列时报错且不写入。
- **FR-022** 查询接口必须支持两种模式：`table`（单表，默认）与 `custom`（自定义 SQL）；`mode` 缺省按 `table` 处理。
- **FR-023** 自定义 SQL 必须先勾选本次使用的表/视图，作为可用范围与**表白名单**；SQL 中出现的所有表必须落在集合内，越界即拒绝。
- **FR-024** 自定义 SQL 只允许单条 `SELECT` 或 `WITH ... SELECT`；必须拒绝 `INSERT/UPDATE/DELETE/DDL/CALL/SET/LOAD DATA`、多语句、`INTO OUTFILE`、`LOAD_FILE`、`SLEEP`、`BENCHMARK`，并在剥离注释后判定。
- **FR-025** 自定义 SQL 的参数只允许 `:name` 形式，值必须由驱动参数化绑定；禁止字符串拼接、禁止在字符串常量内伪装参数。
- **FR-026** `inputSchema` 由参数声明生成（名称、类型、必填、描述、可选 `format`/`enum`）；存在参数未声明类型时不得保存。
- **FR-027** `outputSchema` 优先由「零行探测」（外层 `SELECT * FROM (<SQL>) t LIMIT 0`，超时 10s）得到；
  探测需要示例参数值时由用户提供，缺失必须明确报错；探测失败允许手工声明输出列（名称 + 类型），列清单不得为空。
- **FR-028** 自定义 SQL 运行期必须强制行数上限 500 与超时 60s；超限按上限返回并记录截断日志。
- **FR-029** 自然语言生成 SQL 必须把所选表 schema 作为 system prompt，输出仅填入编辑器、不自动保存；生成结果必须通过与手写 SQL 相同的校验管线；未配置模型时必须明确报错。
- **FR-030** 连接必须具备 `allow_custom_sql` 开关（默认关闭）；关闭时自定义 SQL 模式不可用。建议该连接使用只读账号。

### Key Entities

- **DatabaseInterface（接口定义）**：工具名、中文名、描述、所属连接、表、操作、返回列、写入列、过滤列、主键、
  `inputSchema`、`outputSchema`、创建时间、更新时间；自定义模式下另含模式（`table`/`custom`）、表清单、
  SQL 语句、参数声明（名称/类型/必填/描述）。
- **DatabaseConnection（既有）**：连接名、类型、主机、端口、用户名、密码（不对外）、数据库、时间戳；
  新增 `allow_custom_sql`（默认关闭）。
- **TargetSchema（既有）**：`inputSchema` → 平台 `params`；`outputSchema` 剥信封后 → `dataSchema`；
  映射弹窗消费的字段来源。

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001** 管理员从打开「创建接口」到生成 4 类接口并看到服务重启成功，全程 ≤ 2 分钟。
- **SC-002** 接口生成（含表结构读取与落盘）耗时 ≤ 3 秒（本地 MySQL）。
- **SC-003** 重启后就绪判定 ≤ 20 秒；超时必须给出失败原因，不允许无限等待。
- **SC-004** 4 类操作各完成一次真实调用：查询返回映射字段、新增返回回读行、修改/删除返回受影响行数。
- **SC-005** 映射页零改动即可选中新工具并完成输入/输出映射（不需要新增字段或专门页面）。
- **SC-006** **生成时点**的 schema 与表结构一致：随机抽取 3 张表，逐列核对类型/必填/主键，偏差为 0；表结构变更后由「重新生成」恢复一致（快照策略见 plan D4）。
- **SC-007** 删除连接后其接口全部消失，不残留指向不存在连接的声明。
- **SC-008** 空接口文件下服务可启动，`/health` 200、`/tools` 返回 `[]`。
- **SC-009** 自定义 SQL 从切换模式到生成可用接口 ≤ 3 分钟（含参数声明与一次探测）。
- **SC-010** 安全用例集（多语句、DML/DDL、白名单外、注释绕过、文件读写、睡眠函数）100% 被拒绝，无一执行。
- **SC-011** 自定义 SQL 接口在映射页可选中并完成输入/输出映射，与单表接口体验一致（零平台改动）。

## Assumptions

- 数据库为 MySQL，且连接清单中的库可被 business-mcp 容器访问（同 `optonto-net`）。
- 表结构读取复用 core 既有能力（`information_schema`），不在 business-mcp 重复实现。
- 接口定义由平台生成，允许人工直接编辑；人工改动在下次重启后生效。
- 映射页无需改动：工具 schema 由 `tools/list` 提供，探针剥信封逻辑不变。
- 本特性仅内部开发使用，接受“business-mcp 可读到明文数据库密码”这一边界。
- Java 层业务规则（单号生成、状态机、幂等、库存联动、乐观锁）不再保留，接口为裸 CRUD。
- 存量 8 条映射可通过“工具名沿用旧名”的方式低成本迁移。
- 存量迁移完成后需清理失效的 `target.headers` 与 `output_fields`（迁移辅助，不属于接口能力本身）。
- 自定义 SQL 依赖 `sqlglot` 做语法解析与表白名单校验，参数约定为 `:name`；该连接建议配置只读账号，
  「允许自定义 SQL」开关默认关闭。
- 自然语言生成依赖 core 既有 LLM 配置（`LLM_API_KEY` / `LLM_API_URL` / `LLM_MODEL`）；未配置时功能降级，不影响手写路径。

## Out of Scope

- 自定义 SQL 的写操作、DDL、多语句、存储过程；自动推导多表关联关系（关联由用户显式编写）；
- 非 MySQL 方言；
- 跨接口事务编排；
- 接口级权限与调用审计落盘（鉴权口径同 FR-014，仅应用日志）；
- 表结构变更的自动检测与自动重建（需人工点「重新生成」）。
