# REST 契约：数据库接口

**Feature**: `013-database-interfaces` | **Date**: 2026-12-06

统一约定（章程 VI）：

- 所有响应成功为 2xx + 业务体；失败为错误体 `{code, message, detail}`（由 `main.py` 全局处理器产出）；
- 参数非法 → 400；资源不存在 → 404；冲突 → 409（本特性不产生）；上游失败 → 502；超时 → 504；
- 路径参数（连接名、表名、工具名）一律 URL 编码；
- 不得返回无消费者的字段。

---

## 1. 接口清单

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/database-connections/{name}/interfaces` | 该连接下的接口列表（只读） |
| POST | `/api/database-connections/{name}/interfaces/preview` | 预览生成结果（不落盘、不重启） |
| POST | `/api/database-connections/{name}/interfaces` | 生成并落盘、重启 business-mcp |
| DELETE | `/api/database-connections/{name}/interfaces/{tool}` | 删除接口并重启 |
| POST | `/api/database-connections/{name}/interfaces/{tool}/regenerate` | 按当前表结构重算 schema（保留工具名）并重启 |
| POST | `/api/database-connections/{name}/sql/validate` | 校验自定义 SQL（解析 / 白名单 / 只读 / 参数提取） |
| POST | `/api/database-connections/{name}/sql/probe` | 零行探测输出列，生成 `outputSchema` |
| POST | `/api/database-connections/{name}/sql/generate` | 自然语言生成 SQL（LLM，不落盘） |
| GET | `/api/database-interfaces/summary` | 全部连接的接口计数（一次汇总，供卡片展示） |
| POST | `/api/mcp/{service}/restart` | 通用重启（白名单内服务） |

---

## 2. GET `/api/database-connections/{name}/interfaces`

**响应 200**

```json
{
  "connection": "onto_material",
  "database": "onto_material",
  "interfaces": [
    {
      "name": "query_purchase_record",
      "title": "查询 采购记录",
      "description": "查询 purchase_record（连接 onto_material）",
      "op": "query",
      "tables": ["purchase_record"],
      "connection": "onto_material",
      "param_count": 6,
      "output_count": 5,
      "created_at": "2026-12-06T10:00:00+00:00",
      "updated_at": "2026-12-06T10:00:00+00:00",
      "sql": { "connection": "onto_material", "op": "query", "table": "purchase_record" },
      "inputSchema": { "type": "object", "properties": {} },
      "outputSchema": { "type": "object", "properties": {} }
    }
  ]
}
```

- 列表按 `created_at` 升序；
- `tables: string[]` 是接口涉及的表，**两种模式同一口径**：表/视图型为单元素（落盘 `sql.table`），
  自定义 SQL 为语句实际用到的表（落盘 `sql.tables`，可能多张，去重保序）。前端不区分模式，统一按数组渲染；
- `missing_tables: string[]` 只在表检查成功且**确实有表不存在**时出现，列出缺失的表名（`tables` 的子集），
  仅用于标注，不阻断列表；连接/数据库不可达时**省略该字段**（缺省=未知，前端不得渲染成"已删除"），
  列表仍须正常返回，不得因表检查失败而整体报错；
- 读文件失败（损坏）→ 500 错误体，`detail` 含解析原因；文件缺失 → `interfaces: []`。
- **016 扩展（向后兼容）**：条目追加 `mode`（`table` / `custom` / `script`，恒返回）与 `steps`（**仅 script**），供详情展示与模式区分；`output_count` 对 script 只统计 `result.items.properties`。见 `specs/016-transactional-interface/contracts/rest-api.md` §7.1。
- **2026-12-17 扩展（编辑回显）**：条目追加 `sql`（原始落盘配置，含 `table/select/write/where/require_all/require_any` 或 `tables/statement/params/steps/output_step/output_columns`），供前端「编辑」弹窗还原配置；不参与列表展示，旧响应缺省时前端禁用编辑入口。
- **2026-12-18 扩展（模糊查询）**：查询接口 `sql` 可选 `fuzzy: true`（表模式另带 `fuzzy_fields` 字符串过滤列清单），编辑弹窗原样回显。

---

## 3. POST `/api/database-connections/{name}/interfaces/preview`

**请求**

```json
{
  "table": "purchase_record",
  "ops": [
    {
      "op": "query",
      "params": ["purchaseOrderId", "rawMaterialId"],
      "output_fields": ["purchaseOrderId", "rawMaterialId", "status"],
      "tool_name": "query_purchase_records",
      "title": "查询采购记录"
    },
    {
      "op": "create",
      "params": ["rawMaterialId", "arrivalQuantity"],
      "tool_name": "create_purchase_record"
    }
  ]
}
```

字段说明：

| 字段 | 必填 | 说明 |
|---|---|---|
| `table` | 是 | 表名 |
| `ops[]` | 是 | 至少 1 个，操作不得重复 |
| `ops[].op` | 是 | `query` / `create` / `update` / `delete` |
| `ops[].params` | 否 | 入参列；缺省 = 按操作默认（见 data-model §2.2） |
| `ops[].output_fields` | 否 | 返回列；缺省 = 全列 |
| `ops[].require` | 否 | **仅 query**：入参必填方式（见下）；缺省 = 全部可选 |
| `ops[].fuzzy` | 否 | **仅查询接口（query/custom）**：模糊查询开关（布尔）；缺省 `false`。开启后所有字符串输入参数按包含匹配，非字符串参数保持精确匹配，空串按未传跳过 |
| `ops[].tool_name` | 否 | 缺省 = `op_table` |
| `ops[].title` | 否 | 缺省 = “<操作中文> <表名>” |

`ops[].require`（2026-12-07 新增，只支持**一组** OR）：

| 字段 | 说明 |
|---|---|
| `mode` | `none`（缺省）/ `all`（全必传 → `inputSchema.required`）/ `any`（至少传一个 → `inputSchema.anyOf`） |
| `fields` | 可选；组成员必须是 `params` 的子集，缺省 = 全部 `params`。单字段的 `any` 等价于必填，落到 `required` |

```json
{ "op": "query", "params": ["purchaseOrderId", "rawMaterialName"],
  "require": { "mode": "any" } }
```

落盘为 `sql.require_any: [purchaseOrderId, rawMaterialName]`（`all` 落 `sql.require_all`），
运行面据此在缺参时返回 400（`anyOf` 只是声明，拦不住调用方，必须双写）。
非法值 400：`必填方式只能是 none/all/any`、`必填方式的字段必须是已选过滤字段…`、`设置必填方式前请先选择过滤字段`。

**响应 200**

```json
{
  "tools": [ { "name": "...", "title": "...", "description": "...", "sql": {}, "inputSchema": {}, "outputSchema": {} } ],
  "conflicts": [ "query_purchase_records" ],
  "warnings": [ "表 purchase_record 无主键，已禁用 修改/删除" ]
}
```

- `conflicts` 为与现有接口同名的工具名列表，前端据此提示“将覆盖”；
- `warnings` 用于非阻断提示（无主键、视图、缺注释等）。

**错误**

| 场景 | 状态码 | message 示例 |
|---|---|---|
| 连接不存在 | 404 | 数据库连接不存在：xxx |
| 表不存在 | 404 | 数据表不存在：xxx |
| 视图生成写操作 | 400 | 视图 xxx 不支持 修改/删除 |
| 无主键生成改/删 | 400 | 表 xxx 无主键，无法安全定位行 |
| 缺失列 | 400 | 列不存在：xxx |
| 操作重复 | 400 | 重复的操作：query |

---

## 4. POST `/api/database-connections/{name}/interfaces`

请求体同 preview，额外支持顶层 `overwrite: boolean`（默认 `false`；为 `false` 且存在同名工具时返回 409）。

**响应 200**

```json
{
  "created": ["query_purchase_record"],
  "updated": ["create_purchase_record"],
  "total": 12,
  "restart": { "service": "business", "running": true, "message": "business-mcp 已重启并就绪" }
}
```

**错误**

| 场景 | 状态码 | 说明 |
|---|---|---|
| 同名冲突且未 `overwrite` | 409 | `冲突的工具名：xxx（确认覆盖请传 overwrite=true）` |
| 落盘失败 | 500 | 文件写入失败：原因 |
| 重启失败（容器不存在） | 404 | 容器 optonto-business-mcp 不存在 |
| 重启失败（启动报错/未就绪） | 502 / 504 | 附容器日志尾部（≤1000 字符） |

**语义保证**：先落盘后重启。重启失败不回滚文件，响应中 `restart.running=false` 并给出原因；用户可重试或手工 `docker restart`。

---

## 5. DELETE `/api/database-connections/{name}/interfaces/{tool}`

**响应 200**

```json
{
  "removed": "query_purchase_record",
  "total": 11,
  "restart": { "service": "business", "running": true, "message": "business-mcp 已重启并就绪" }
}
```

**错误**：工具不存在 → 404；重启失败语义同上。

---

## 6. POST `/api/mcp/{service}/restart`

`service ∈ {ontology-query, common-function, function-executor, data-engine, business}`（白名单外 404）。

**响应 200**

```json
{ "message": "MCP 服务已重启", "running": true, "container": "optonto-business-mcp" }
```

**错误**：容器不存在 → 404；Docker 操作失败 → 502；`/health` 20s 未就绪 → 504（附日志尾部）。

---

## 7. 汇总与重新生成

### 7.1 GET `/api/database-interfaces/summary`

独立资源前缀，避免与 `/{name}` 路由冲突。

**响应 200**

```json
{
  "connections": [
    { "connection": "onto_material", "total": 4,
      "by_mode": { "table": 4, "custom": 0, "script": 0 },
      "by_op": { "query": 1, "create": 1, "update": 1, "delete": 1 } }
  ]
}
```

- 一次请求覆盖全部连接，供卡片计数（FR-009）；不得按连接逐个请求；
- 无接口的连接可不返回，前端按 0 处理；
- 文件损坏 → 500；文件缺失 → `connections: []`；
- **016 扩展（向后兼容）**：追加 `by_mode {table,custom,script}`；`by_op` **只统计 `table` 模式**，
  `total = table + custom + script`（否则 `mode=script` 会以 `op: query` 混进「查」的计数）。
  见 `specs/016-transactional-interface/contracts/rest-api.md` §7.2。

### 7.2 POST `/api/database-connections/{name}/interfaces/{tool}/regenerate`

无请求体。按**当前**表结构重算该工具的 `sql`/`inputSchema`/`outputSchema`；
保留 `name`、`title`、`created_at`，刷新 `updated_at`；随后重启 business-mcp。

**响应 200**

```json
{
  "interface": { "name": "query_purchase_record", "updated_at": "..." },
  "restart": { "service": "business", "running": true, "message": "business-mcp 已重启并就绪" }
}
```

**错误**：工具不存在 404；表不存在 404；表中缺列 400（`message` 指出缺失列，不写入）；重启失败语义同 §4。

---

## 8. 自定义 SQL 辅助端点

三者都不落盘、不重启；保存仍走 `POST .../interfaces`（`ops[].mode = custom`）。

字段命名对照（避免与单表模式混淆）：

| 请求字段 | 落盘字段 | 用途 |
|---|---|---|
| `params` | `sql.where` / `sql.write` / `sql.pk` | **单表**模式的列名（按操作含义分配） |
| `output_fields` | `sql.select` | **单表**模式的返回列名 |
| `sql_params` | `sql.params` | **自定义**模式的参数声明（名称/类型/必填） |
| `require` | `sql.require_any` | **自定义**模式只接受 `{mode: "any", fields: [...]}`：成员须是已声明参数且 ≥2；AND 由逐参数 `required` 表达，传 `all` 直接 400 |
| `output_columns` | 写入 `outputSchema`（无独立字段） | **自定义**模式的手工声明返回列 |

自定义模式的「至少传一个」在编辑器里写成一行指令 `# any: a, b`（另见 §8），运行期语义见
`interfaces-yaml.md`：未传的可选参数按 `NULL` 绑定，所以语句要写成
`(:a IS NULL OR col = :a)`；组内一个都没传 → 400。

### 8.1 POST `/api/database-connections/{name}/sql/validate`

**请求**

```json
{
  "tables": ["purchase_record", "inventory"],
  "statement": "SELECT p.raw_material_name, SUM(p.arrival_quantity) qty FROM purchase_record p JOIN inventory i ON i.raw_material_id = p.raw_material_id WHERE p.purchase_time >= :startDate GROUP BY p.raw_material_name"
}
```

**响应 200**

```json
{
  "ok": true,
  "tables": ["purchase_record", "inventory"],
  "params": ["startDate"],
  "warnings": []
}
```

**错误 400**（`message` 必须指出具体原因）：

| 场景 | message 示例 |
|---|---|
| 多语句 | 只允许单条 SQL |
| 非查询语句 | 只允许 SELECT / WITH 查询 |
| 越界表 | 表 x 不在本次选中的表内 |
| 危险函数 | 禁止使用 SLEEP/BENCHMARK/LOAD_FILE，以及 LOAD DATA |
| 伪参数 | 参数 x 出现在字符串常量中，请改用 :x |

### 8.2 POST `/api/database-connections/{name}/sql/probe`

**请求**

```json
{
  "tables": ["purchase_record", "inventory"],
  "statement": "...",
  "params": [{ "name": "startDate", "type": "string", "format": "date" }],
  "sample_values": { "startDate": "2026-12-01" }
}
```

**响应 200**

```json
{
  "columns": [
    { "name": "raw_material_name", "type": "string" },
    { "name": "qty", "type": "integer" }
  ],
  "outputSchema": { "type": "object", "properties": { "result": { "type": "array" } } },
  "warnings": []
}
```

**错误**：参数缺示例值 → 400（提示填写 `sample_values`）；探测超时（10s）→ 504；权限不足 → 400（提示检查账号）。

规则：

- 探测实现固定为 `SELECT * FROM ( <SQL> ) AS _probe LIMIT 0`，禁止改写成真实执行；
- 必填参数缺少 `sample_values` 时不得“猜值”，直接 400；
- 请求体可带 `output_columns`（名称 + 类型）跳过探测，直接生成 `outputSchema`（用于无权限探测或 `SLEEP` 类被拒场景的兜底）；
- 手工声明与探测结果**不得同时为空**，否则 400。

### 8.3 POST `/api/database-connections/{name}/sql/generate`

**请求**

```json
{ "tables": ["purchase_record", "inventory"], "description": "按原材料汇总本月采购量" }
```

**响应 200**

```json
{ "statement": "SELECT ... WHERE p.purchase_time >= :startDate GROUP BY ...", "warnings": [] }
```

**错误**：

| 场景 | 状态码 | 说明 |
|---|---|---|
| 未配置模型 | 503 | 未配置 LLM_API_KEY，无法生成，请手写 |
| 模型超时（>30s） | 504 | 生成超时，请重试或手写 |
| 生成结果未通过校验 | 200 + `warnings` | 返回原文并附校验失败原因，由前端提示；不自动保存 |
| 描述为空 | 400 | 请填写查询描述 |

---

## 9. 前端类型同源（必须同批修改）

`frontend/src/api/database-connections.ts`：

```ts
export interface DatabaseInterface {
  name: string; title: string; description: string;
  op: 'query' | 'create' | 'update' | 'delete';
  /** 涉及的表：表/视图型单元素，自定义 SQL 为语句实际用到的表 */
  tables: string[]; connection: string;
  param_count: number; output_count: number;
  created_at: string; updated_at: string;
  /** 已不存在的表（仅表检查成功且确实缺失时出现；缺省=未知） */
  missing_tables?: string[];
  inputSchema: Record<string, unknown>;
  outputSchema: Record<string, unknown>;
}

export interface InterfaceSummaryItem {
  connection: string;
  total: number;
  by_op: { query: number; create: number; update: number; delete: number };
}

export interface InterfaceOpInput {
  op: 'query' | 'create' | 'update' | 'delete';
  /** 单表模式：作为过滤 / 写入 / 定位的列名 */
  params?: string[];
  /** 单表模式：返回列名 */
  output_fields?: string[];
  /** 仅 query：入参必填方式（缺省 none = 全可选） */
  require?: { mode: 'none' | 'all' | 'any'; fields?: string[] };
  /** 查询接口：模糊查询开关（缺省 false；字符串参数按包含匹配） */
  fuzzy?: boolean;
  tool_name?: string; title?: string;
  mode?: 'table' | 'custom';
  /** custom：本次可用表/视图（表白名单） */
  tables?: string[];
  /** custom：单条 SELECT / WITH 语句 */
  statement?: string;
  /** custom：参数声明 */
  sql_params?: Array<{
    name: string; type: 'string' | 'integer' | 'number' | 'boolean';
    required?: boolean; description?: string; format?: string; enum?: string[];
  }>;
  /** custom：只支持 mode=any（至少传一个），fields 为 sql_params 里的参数名 */
  require?: { mode: 'any'; fields: string[] };
  /** custom：手工声明输出列（探测失败时使用；名称与类型必填） */
  output_columns?: Array<{
    name: string; type: 'string' | 'integer' | 'number' | 'boolean';
    description?: string;
  }>;
}

export interface CustomSqlValidate {
  ok: boolean; tables: string[]; params: string[]; warnings: string[];
}

export interface CustomSqlColumn { name: string; type: string; description?: string }

export interface CustomSqlProbe {
  columns: CustomSqlColumn[];
  outputSchema: Record<string, unknown>;
  warnings: string[];
}

export interface CustomSqlGenerate { statement: string; warnings: string[] }

export interface InterfacePreview {
  tools: Array<{ name: string; title: string; description: string; sql: Record<string, unknown>;
                 inputSchema: Record<string, unknown>; outputSchema: Record<string, unknown> }>;
  conflicts: string[]; warnings: string[];
}

export interface InterfaceRestart { service: string; running: boolean; message: string }
```

函数清单（`frontend/src/api/database-connections.ts`）：

- `listInterfaces(connection)`
- `previewInterfaces(connection, body)`
- `createInterfaces(connection, body, overwrite)`
- `deleteInterface(connection, tool)`
- `regenerateInterface(connection, tool)`
- `getInterfaceSummary()`
- `validateSql(connection, body)`
- `probeSql(connection, body)`
- `generateSql(connection, body)`

响应字段与本节逐字一致；不得出现前端未消费字段。
