# 数据模型：数据库接口（按表生成 MCP 工具）

**Feature**: `013-database-interfaces` | **Date**: 2026-12-06

## 1. 实体关系

```text
DatabaseConnection（既有，.data/database/connections.json）
        │ 1
        │
        │ N        connection 以“名称”引用（不加外键、不复制密码）
DatabaseInterface（新增，.data/business_interfaces/interfaces.yaml）
        │ 1
        │
        │ 1        tools/list 投影
MCP Tool（运行期内存对象：name/title/description/inputSchema/outputSchema）
        │
        │ 被引用
TargetSchema（设计期映射：params ← inputSchema，dataSchema ← 剥信封后的 outputSchema）
```

- 连接改名 → 级联更新接口的 `connection`；
- 连接删除 → 级联删除其全部接口（二次确认中说明）；
- 接口与表：接口记录表名与列清单，但不复制表结构（表结构变更后需重新生成）。

## 2. DatabaseInterface（接口定义）

落盘形态（YAML 条目）：

| 字段 | 类型 | 必填 | 来源 | 说明 |
|---|---|---|---|---|
| `name` | string | 是 | 生成或用户填写 | 全局唯一工具名；冲突则拒绝或提示覆盖 |
| `title` | string | 是 | 默认“<操作> <表名>” | 协议 `Tool.title`，前端工具下拉展示 |
| `description` | string | 是 | 自动生成 | 含连接名、表名；写操作追加“破坏性操作” |
| `sql.connection` | string | 是 | 当前连接名 | 对应 `connections.json` |
| `sql.op` | enum | 是 | 用户勾选 | `query` / `create` / `update` / `delete` |
| `sql.table` | string | 是 | 用户选表 | 必须在 `information_schema` 白名单内 |
| `sql.select` | string[] | 条件 | 用户选返回列 | `query` 必填；`create` 用于回读，可空（空则只返回 affected_rows） |
| `sql.write` | string[] | 条件 | 用户选入参列 | `create` / `update` 必填且非空 |
| `sql.where` | string[] | 条件 | 用户选过滤列 | `query` 可空（空即无条件，但有行数上限） |
| `sql.require_all` | string[] | 否 | `ops[].require.mode=all` | `query` 用；必须是 `where` 的子集，全部必传（生成 `inputSchema.required`） |
| `sql.require_any` | string[] | 否 | `ops[].require.mode=any` | `query` 用 `where` 子集、`custom` 用 `params[].name` 子集，且至少 2 个；至少传一个（生成 `inputSchema.anyOf`）。与 `require_all` 互斥 |
| `sql.fuzzy` | bool | 否 | `ops[].fuzzy` | 仅查询接口（`query` / `custom`）可用；缺省 `false`。开启后所有字符串输入参数按包含匹配（`LIKE`，参数值转义 `%`/`_`/`\`），空串按未传跳过（不匹配所有行），非字符串参数保持精确匹配 |
| `sql.fuzzy_fields` | string[] | 条件 | 表模式生成（字符串过滤列） | 仅表模式且 `sql.fuzzy=true` 时落盘；必须是 `sql.where` 的子集，运行期只对这些列走 `LIKE` |
| `sql.pk` | string[] | 条件 | 主键列 | `update` / `delete` 必填；`create` 回读时用于定位 |
| `sql.mode` | enum | 否 | 缺省 `table` | `table`（单表）/ `custom`（自定义 SQL） |
| `sql.tables` | string[] | 条件 | 用户勾选 | `custom` 必填；本次可用表/视图，同时作为**表白名单** |
| `sql.statement` | string | 条件 | 用户输入 / AI 生成 | `custom` 必填；单条 `SELECT` / `WITH ... SELECT`；长度 ≤ 20000 |
| `sql.params` | array | 条件 | 参数声明 | `custom` 使用；每项 `{name,type,required,description?,format?,enum?}` |
| `inputSchema` | object | 是 | 生成 | 标准 JSON Schema，属性只含入参 |
| `outputSchema` | object | 是 | 生成 | 只描述 `data`，不含信封 |
| `created_at` | string | 是 | 生成时间 | UTC ISO8601 |
| `updated_at` | string | 是 | 覆盖/重新生成时间 | UTC ISO8601 |

### 2.1 四类操作的字段矩阵

| 操作 | `select` | `write` | `where` | `pk` | inputSchema 必填 | outputSchema |
|---|---|---|---|---|---|---|
| `query` | 返回列（非空） | — | 过滤列（可空） | 可选（无主键也可） | 缺省无（全部可选）；`require_all` → 全必传；`require_any` → 至少传一个 | `{result: [select 列]}` |
| `create` | 回读列（可空） | 写入列（非空） | — | 回读定位（有自增主键时用 lastrowid） | 非空且无默认值的列 | `select` 非空 → `{result: [select 列]}`；`select` 为空 → `{affected_rows}` |
| `update` | — | 可改列（非空） | — | 主键（必填） | 主键 | `{affected_rows}` |
| `delete` | — | — | — | 主键（必填） | 主键 | `{affected_rows}` |
| `custom`（仅查询） | — | — | — | — | 由 `params` 的 `required` 决定 | `{result: [探测列]}` |

### 2.2 inputSchema 生成细则

- 每个入参列生成 `{type, description?, maxLength?, enum?, format?}`；
- `description` 取列注释；无注释时不写（不写空串）；
- `query` 额外追加：
  - `limit`：`{type: integer, minimum: 1, maximum: 500, default: 100}`；
  - `offset`：`{type: integer, minimum: 0, default: 0}`；
- `required` 列表按上表生成；「改」除主键外无必填；
- `query` 的必填方式（2026-12-07）：`require_all` → 直接进 `required`；`require_any`（≥2 字段）→
  `anyOf: [{required:[f1]}, {required:[f2]}, …]`（每个分句一个字段，整体语义 = 至少传一个），
  不进顶层 `required`；单字段 `any` 收敛为 `required`。工具 `description` 同步用中文写死
  「过滤条件 a、b 必传 / 至少需传一个」——`anyOf` 常被调用方忽略，只靠 schema 拦不住；
- 自增列在 `create` 中不出现；
- `custom`：每个 `params` 项生成一个属性（`type` 必填，`format`/`enum` 可选，`description` 取自声明），
  `required` 取声明中 `required: true` 的集合；未声明类型的参数不得保存；
- 模糊查询（2026-12-18）：`sql.fuzzy=true` 时，参与模糊的字符串参数/列在 `description` 追加
  「模糊匹配（包含）」，工具 `description` 同步说明；运行期 `=` 与直接 `LIKE :p` 改为包含匹配
  （`LIKE %转义值%`），非字符串列/参数与其它比较符（`>=` 等）保持原语义；空串视为未传。

### 2.3 outputSchema 生成细则

- 查询：`{type: object, properties: {result: {type: array, items: {type: object, properties: <select 列>}}}, required: [result]}`；
- 新增：`select` 非空时同查询（回读 `result` 数组，`items.properties` 为 select 列）；`select` 为空时
  `{type: object, properties: {affected_rows: {type: integer}}, required: [affected_rows]}`；
- 修改/删除：`{type: object, properties: {affected_rows: {type: integer}}, required: [affected_rows]}`；
- `data` 内的对象可含 `null`（失败时 `data` 为 null，由服务端信封声明负责）；
- `custom` 的 `output_columns`（手工声明）只存在于**保存请求**；落盘只写最终 `outputSchema`，
  不保留独立字段，避免出现两份真值。探测结果与手工声明同时存在时，以手工声明为准并在响应 `warnings` 说明。

## 3. 类型映射

| MySQL `data_type` / `column_type` | JSON Schema | 附加 |
|---|---|---|
| `char` / `varchar` | `string` | `maxLength`（解析长度） |
| `text` / `mediumtext` / `longtext` | `string` | — |
| `tinyint(1)` | `boolean` | — |
| `tinyint` / `smallint` / `mediumint` / `int` / `bigint` | `integer` | `bigint` 可加 `format: int64` |
| `decimal` / `numeric` | `string` | 描述注明“小数字符串，保精度” |
| `float` / `double` | `number` | — |
| `date` | `string` | `format: date` |
| `datetime` / `timestamp` | `string` | `format: date-time` |
| `enum('a','b')` | `string` + `enum: ["a","b"]` | 解析 `column_type` |
| `json` | `object` | — |
| `blob` / `binary` / 其他 | `string` | 描述注明二进制/不支持（不阻断生成） |

### 3.1 自定义 SQL 的探测类型映射（`cursor.description`）

探测拿不到 `information_schema` 的 `data_type`，只有驱动返回的类型码，需单独映射（新增
`_json_type_from_code(type_code)`，不由 `_json_type` 复用）：

| MySQL 类型码（`FIELD_TYPE`） | JSON Schema |
|---|---|
| `TINY`（1）且为布尔语义无法判定 | `integer`（不推断 boolean，避免误判） |
| `SHORT/LONG/INT24/LONGLONG/YEAR` | `integer` |
| `DECIMAL/NEWDECIMAL` | `string`（保精度） |
| `FLOAT/DOUBLE` | `number` |
| `DATE/NEWDATE` | `string` + `format: date` |
| `DATETIME/TIMESTAMP` | `string` + `format: date-time` |
| `TIME` | `string` |
| `BIT` | `integer` |
| `JSON` | `object` |
| `BLOB/TINY_BLOB/MEDIUM_BLOB/LONG_BLOB` | `string` |
| 其余（字符串/枚举/集合等） | `string` |

## 4. 校验规则

### 4.1 生成时（core）

1. 连接存在（否则 404）；
2. 表在 `information_schema.TABLES` 白名单内（否则 404）；
3. 表类型为 `BASE TABLE` 才允许写操作；`VIEW` 只允许 `query`；
4. `update` / `delete` 要求存在主键列（`COLUMN_KEY = 'PRI'`），否则 400；
5. 用户选择的列必须存在于当前表结构（否则 400，并列出缺失列）；
6. `create.write` 不得包含自增列；
7. 工具名符合 `^[a-zA-Z_][a-zA-Z0-9_]*$`，且不与现有其他工具的 `name` 冲突（冲突时返回冲突清单，由前端确认覆盖）；
8. 同一请求内操作不得重复（同一 op 出现两次报 400）。
9. `custom`：`tables` 非空且均在当前连接可见范围内；`statement` 非空、≤20000 字符；
10. `custom` 的 SQL 中所有 `FROM`/`JOIN` 表必须属于 `tables`（含视图），越界即拒绝；
11. `custom` 只允许单条 `SELECT` / `WITH ... SELECT`；拒绝 DML/DDL/多语句/`INTO OUTFILE`/`LOAD_FILE`/`SLEEP`/`BENCHMARK`（剥离注释后判定）；
12. `custom` 的参数必须全部有声明且类型合法（`string/integer/number/boolean`）；字符串常量内的伪参数报错；
13. `custom` 的 `outputSchema` 列清单不得为空（探测结果或手工声明）。

### 4.2 落盘时（core）

- 使用 `fs_store.write_yaml` 原子替换；
- 读改写整段在模块级锁内完成（单进程假设，与 012 一致）；
- 同名覆盖时保留 `created_at`、刷新 `updated_at`。

### 4.3 启动时（business-mcp）

- 文件缺失 → 空清单，正常启动；
- 文件为空内容 → 空清单，正常启动；
- YAML 损坏 → 启动失败，打印文件路径与解析错误；
- 条目缺字段 / `op` 非法 / 工具名重复 → 启动失败，打印 `tools[i](name)` 定位；
- 每条必须带 `inputSchema`（object）与 `outputSchema`（object）；
- `mode: custom` 时额外要求：`op` 必须为 `query`；`tables` 非空；`statement` 非空且 ≤20000；
  `params` 每项必须有 `name` 与合法 `type`（`string/integer/number/boolean`）；
  `require_any`（若有）必须是 `params[].name` 的子集且 ≥2 个，`require_all` 在自定义模式下不允许；
  `outputSchema.properties.result.items.properties` 不得为空。

## 5. 状态与生命周期

```text
[未创建]
   ├─ 单表模式：选表 + 选操作 + 选参数
   └─ 自定义模式：选表（白名单）→ 手写 / AI 生成 SQL → 解析参数 → 探测输出 → 校验
   ▼
[预览]（不落盘；探测也只读）
   │ 确认
   ▼
[已写入] ──重启──▶ [生效] ──tools/list──▶ 映射页可见
   │                     │
   │ 删除                │ 重新生成（覆盖；custom 重新探测）
   ▼                     ▼
[已移除] ──重启──▶ [工具消失]      [已写入]（updated_at 刷新）──重启──▶ [生效]
```

- **预览**：纯读，不写文件、不重启；
- **写入**：落盘成功后立即重启；重启失败不改变“已写入”状态，用户可重试；
- **生效**：以 `/health` 200 为准，不以容器 `running` 为准；
- **重新生成**：按当前表结构重算 schema，保留工具名与描述（`updated_at` 刷新）；
- **删除**：移除条目后重启；若重启失败，文件已是删除后状态，可重试。

## 6. 并发与一致性

- **生成/删除**：模块级 `threading.Lock` 保护“读 → 改 → 写”；
- **文件原子性**：`fs_store` 临时文件 + `os.replace`，读方不会看到半成品；
- **重启并发**：同一服务同时多次重启以最后一次为准；接口返回各自的重启结果，不阻塞文件操作；
- **外部客户端调用**：重启期间返回 `isError`，由客户端重试；不保证零中断（写入前后各 1 次重启窗口）。

## 7. 级联与引用完整性

| 事件 | 处理 |
|---|---|
| 连接改名 | 更新所有 `sql.connection == 旧名` 的接口为新名，不重启（工具名与 schema 不变） |
| 连接删除 | 二次确认中列出将删除的接口数量；确认后删除接口并重启 |
| 连接改库/改地址 | 接口不动；重启后按新参数执行（失败由调用错误暴露） |
| 表删除 | 查看接口时标注“表已不存在”；生成/重新生成报错；不自动删除接口 |

## 8. 容量与投影

- 接口数量预期 <50；`GET interfaces` 一次返回全部，不做分页（超出后另评估）；
- 列表投影（不含 schema，减少体积）：`name`、`title`、`op`、`tables`、`connection`、`param_count`、`output_count`、`created_at`、`updated_at`、`missing_tables`；
  - `tables`：接口涉及的表，**表型与自定义 SQL 同一口径**（表/视图型单元素、自定义为解析出的多表），由 `services/interface_schema.source_tables` 单点派生；
  - `missing_tables`：读取时该连接下哪些表已不存在（`tables` 的子集，不阻断列表，供详情标注）；连接/数据库不可达时省略该字段（缺省=未知），前端不得渲染成"已删除"；
- **汇总投影**（供卡片计数，一次请求覆盖全部连接）：
  `[{ connection, total, by_op: { query, create, update, delete } }]`；
  仅统计，不含接口明细，避免前端按连接逐个请求（FR-009）；
- 详情投影：完整 `sql`、`inputSchema`、`outputSchema`、`description`；
- 列表与详情按同一响应返回（接口数少时简单优先）；若体积成为问题，再拆详情端点。
