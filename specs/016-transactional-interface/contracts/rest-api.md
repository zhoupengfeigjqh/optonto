# REST 契约：数据库接口 · 事务接口（`mode: script`）

**Feature**: `016-transactional-interface` | **Date**: 2026-12-13 | **上游**: [013 契约](../../013-database-interfaces/contracts/rest-api.md)

本特性**不新增端点**，只在既有创建/预览端点的 `ops[]` 里新增 `mode = "script"` 分支，
并在列表/汇总响应中**追加可选字段**（`mode` / `steps` / `by_mode`，向后兼容）。
`table` / `custom` 两种模式的请求体、响应体、状态码与文案**逐字不变**（FR-013）。

统一约定（章程 VI）：成功 2xx + 业务体；失败 `{code, message, detail}`（`main.py` 全局处理器）；
参数非法 400、资源不存在 404、同名冲突 409；路由层不抛 `HTTPException`，业务失败抛
`errors.InvalidInputError` / `ResourceConflictError`（`core-backend/errors.py`）。

---

## 1. 端点

| 方法 | 路径 | 本特性涉及 |
|---|---|---|
| POST | `/api/database-connections/{name}/interfaces/preview` | 新增 script 分支（不落盘、不重启） |
| POST | `/api/database-connections/{name}/interfaces` | 新增 script 分支（落盘 + 重启） |
| GET | `/api/database-connections/{name}/interfaces` | 条目追加 `mode` / `steps`（见 §7） |
| GET | `/api/database-interfaces/summary` | 追加 `by_mode`，`by_op` 只统计表模式（见 §7） |
| DELETE | `/api/database-connections/{name}/interfaces/{tool}` | 完全复用 |
| POST | `/api/database-connections/{name}/interfaces/{tool}/regenerate` | 事务接口**不支持**，返回 400（见 §6） |

**关键差异**：script 分支**不读表结构、不连业务库、不探测列**。
`_needs_table_schema()`（`core-backend/services/database_interfaces.py:222-228`）必须把 script 条目排除，
否则会先触发「请先选择数据表」而永远进不到 script 分支。

**入口开关**：连接的 `allow_custom_sql` 语义为「允许手写 SQL（查询或写事务）」——关闭时
「自定义 SQL 查询」与「使用自定义事务」两个入口都不渲染；**服务端同样拦截**：创建/预览 script 条目时
`_build_script_tool` 必须校验 `conn.allow_custom_sql`，否则 400（与 013 的 `_build_custom_tool` 同口径，
避免绕过界面直接调 API）。写权限仍由数据库账号决定，平台只做提示。

---

## 2. 请求体（preview 与 create 共用）

```jsonc
POST /api/database-connections/onto_material/interfaces/preview
{
  "ops": [
    {
      "mode": "script",
      "op": "query",
      "tool_name": "tx_stock_in",
      "title": "入库事务",
      "tables": ["inventory", "purchase_record"],
      "sql_params": [
        { "name": "materialId", "type": "string", "required": true, "title": "物料编号" },
        { "name": "qty",        "type": "number", "required": true, "title": "数量" },
        { "name": "orderId",    "type": "string", "required": true, "title": "单据编号" }
      ],
      "steps": [
        { "op": "update",
          "statement": "UPDATE inventory SET available_quantity = available_quantity - :qty, consumed_quantity = consumed_quantity + :qty WHERE raw_material_id = :materialId AND available_quantity >= :qty",
          "expect_affected": 1 },
        { "op": "update",
          "statement": "UPDATE purchase_record SET status = '已入库' WHERE purchase_order_id = :orderId AND status = '待入库'",
          "expect_affected": 1 }
      ],
      "output_step": 2
    }
  ],
  "overwrite": false
}
```

| 字段 | 必填 | 类型 | 约束 |
|---|---|---|---|
| `ops[]` | 是 | array | 允许与 `table` / `custom` 条目同批提交；`mode=script` **至多一项** |
| `ops[].mode` | 是 | `"script"` | 显式传；缺省按 `table` 处理 |
| `ops[].op` | 是 | `"query"` | 固定值：供 `_assemble` 合法性判定与去重键使用；**运行期分派只看 `mode`** |
| `ops[].tool_name` | 否 | string | 缺省 `tx_<自定义名>`；须匹配 `^[a-zA-Z_][a-zA-Z0-9_]*$` |
| `ops[].title` | 否 | string | 缺省「自定义事务」 |
| `ops[].tables` | 是 | string[] | 非空，去重保序；同时作为步骤语句的**表白名单**（创建期不校验表是否存在） |
| `ops[].sql_params` | 是 | array | 可为 `[]`；`{name, type, required?, title?, format?, enum?}`，复用 `normalize_params` |
| `ops[].steps` | 是 | array | 1..20 项，按下标（1 起）顺序执行 |
| `ops[].steps[].op` | 是 | enum | `insert` / `update` / `delete` / `query` |
| `ops[].steps[].statement` | 是 | string | 单条 SQL，≤20000 字符（`sql_guard.MAX_SQL_LEN`） |
| `ops[].steps[].expect_affected` | 写步骤必填 | integer | ≥0；前端默认填 1 |
| `ops[].steps[].expect_rows` | `query` 步骤必填 | integer | ≥0；`0` 表示「必须不存在」；前端默认填 1 |
| `ops[].output_step` | 否 | integer | 1..`len(steps)`，缺省 = 最后一步 |
| `ops[].output_columns` | 条件 | array | 输出步骤为 `query` 时必填；为写步骤时可省（等价 `affected_rows/integer`） |

约束补充：

- `sql_params` 只声明**接口入参**；步骤语句里的 `:name` 必须 ⊆ `sql_params[].name`，
  未被任何步骤使用的声明参数**不报错**（单向校验，与 `sql_guard.check_declared` 的双向口径不同）。
- 一个步骤只允许一条语句；`REPLACE INTO` 拒绝；`steps[].op` 必须与语句类型一致。
- 不自增主键回读、不跨步骤传值（FR-019）：需要键值时由调用方传入。

---

## 3. POST `.../interfaces/preview` 响应

```json
{
  "tools": [
    {
      "name": "tx_stock_in",
      "title": "入库事务",
      "description": "按 2 步顺序执行事务（连接 onto_material；涉及 inventory、purchase_record）。破坏性操作：任一步失败整体回滚。",
      "sql": {
        "connection": "onto_material",
        "op": "query",
        "mode": "script",
        "tables": ["inventory", "purchase_record"],
        "params": [{ "name": "materialId", "type": "string", "required": true }],
        "steps": [
          { "op": "update", "statement": "UPDATE ...", "expect_affected": 1 }
        ],
        "output_step": 2,
        "output_columns": [{ "name": "affected_rows", "type": "integer" }]
      },
      "inputSchema": { "type": "object", "properties": {}, "required": [] },
      "outputSchema": {
        "type": "object",
        "properties": {
          "steps": { "type": "array", "items": { "type": "object" } },
          "result": { "type": "array", "items": { "type": "object" } }
        },
        "required": ["steps"]
      }
    }
  ],
  "conflicts": ["tx_stock_in"],
  "warnings": ["事务接口会执行写操作，请使用具备必要权限的数据库账号"]
}
```

- `description` 必须同时含「事务」与「破坏性」（013 契约 §2 对写操作的要求）；
- `inputSchema` 取 `params_input_schema(params)`，不加 `limit` / `offset`；
- `outputSchema` 描述**信封内 `data`**（server 侧再用 `data_schema_to_output_schema` 包信封），
  由 `transaction_script.script_output_schema(output_columns)` 生成：`steps` 恒在；
  `output_columns` 非空时追加 `result`（写步骤省略时按 `affected_rows` 生成，且**落盘显式写入**）；
- `conflicts` 语义与 013 一致：与现有接口同名即列出，前端据此决定 `overwrite`。

---

## 4. POST `.../interfaces` 响应

请求体同 §2（`overwrite` 仅此端点有效，缺省 `false`）。响应结构与 013 完全相同：

```json
{
  "created": ["tx_stock_in"],
  "updated": [],
  "total": 13,
  "restart": { "service": "business", "running": true, "message": "business-mcp 已重启并就绪" }
}
```

语义保证（沿用 013 §4）：先落盘后重启；重启失败不回滚文件，`restart.running=false` 并附原因。
`created_at` / `updated_at` 由 `create_interfaces` 统一写入（UTC ISO 秒级）。

---

## 5. 创建期校验（全部为 400，`detail` 为与 `message` 相同的中文文案）

校验位置：`core-backend/services/transaction_script.py`（新增），由 `_assemble` 在 script 分支调用。
`main.py` 的 `DomainError` 处理器对非字符串 `detail` 会 `json.dumps` 折叠，因此**不得传结构化对象**，
步骤信息写进文案本身。

| 场景 | message |
|---|---|
| 模式非三值之一 | `不支持的模式：xxx` |
| 连接未开启「允许自定义 SQL」 | `该连接未开启「允许自定义 SQL」，无法创建事务接口` |
| `op` 未传 | `不支持的操作：（空）` |
| script 条目超过一个 | `重复的自定义事务` |
| `tables` 为空 | `请至少勾选一张表` |
| `steps` 为空 | `自定义事务至少需要一个步骤` |
| `steps` 超过 20 | `自定义事务最多 20 个步骤` |
| 无任何写步骤 | `事务至少需要一个写步骤（insert/update/delete）` |
| 步骤 `op` 非法 | `第 N 步：不支持的操作：xxx（可选 insert/update/delete/query）` |
| 语句为空 | `第 N 步：请填写 SQL 语句` |
| 语句超过 20000 字符 | `第 N 步：语句超过 20000 字符` |
| 多语句 | `第 N 步：只允许单条 SQL` |
| DDL / `REPLACE INTO` | `第 N 步：禁止 DDL 与 REPLACE（只允许 INSERT/UPDATE/DELETE/SELECT）` |
| 语句类型与 `op` 不符 | `第 N 步：语句是 UPDATE，与声明的 insert 不一致` |
| 引用未勾选的表 | `第 N 步：表 xxx 不在本次勾选的表内` |
| 引用未声明的参数 | `第 N 步：参数 xxx 未在接口参数中声明` |
| 写步骤缺 `expect_affected` | `第 N 步：写步骤必须声明期望影响行数` |
| 守卫步骤缺 `expect_rows` | `第 N 步：守卫查询必须声明期望返回行数（0 表示必须不存在）` |
| 期望行数非非负整数 | `第 N 步：期望行数必须是非负整数` |
| `output_step` 越界 | `输出步骤超出范围：N（共 M 步）` |
| `output_step` 为查询步但无输出列 | `输出步骤是查询步骤，请声明输出列` |
| `tool_name` 非法 | `工具名不合法：xxx（仅允许字母、数字、下划线，且不以数字开头）` |
| 同名且未 `overwrite` | 409 `冲突的工具名：xxx（确认覆盖请传 overwrite=true）` |

**不在此阶段校验**：表是否真实存在、列是否存在、账号是否有写权限——需要连业务库，与「创建不连库」
的决策（research D8）冲突，统一留到首次调用时由数据库报错并经 `contracts/tool-contract.md` §3 归类。

---

## 6. 不支持的操作

| 端点 | 对 script 接口的行为 |
|---|---|
| `POST .../{tool}/regenerate` | 400 `事务接口不支持重新生成：请编辑步骤后覆盖保存` |
| `DELETE .../{tool}` | 正常删除（沿用 013） |

「覆盖保存」即重新走 `POST .../interfaces` 并带 `overwrite: true`。

---

## 7. 列表与汇总的契约扩展（FR-016 / FR-020）

### 7.1 `GET /api/database-connections/{name}/interfaces` 条目追加

```jsonc
{
  "name": "tx_stock_in",
  "title": "入库事务",
  "op": "query",
  "mode": "script",                      // 新增：table | custom | script（恒返回）
  "steps": [                              // 新增：仅 script 返回
    { "op": "update", "statement": "UPDATE ...", "expect_affected": 1 },
    { "op": "update", "statement": "UPDATE ...", "expect_affected": 1 }
  ],
  "tables": ["inventory", "purchase_record"],
  "output_count": 1,
  "sql": {                               // 2026-12-17：原始落盘配置，供编辑弹窗回显
    "mode": "script", "tables": ["inventory", "purchase_record"],
    "params": [], "steps": [], "output_step": 2,
    "output_columns": [{ "name": "affected_rows", "type": "integer" }]
  }
}
```

- `mode` 供前端选择详情渲染分支与卡片分组；`steps` 供详情展示（FR-016）；两者均为**新增可选字段**，
  013 的既有解析不受影响；
- `output_count` 对 script **只统计 `result.items.properties`**，`steps` 不计入输出列数；
- `sql` 为 2026-12-17 追加的编辑回显字段（三模式同权），前端编辑事务时从 `sql.steps/output_step/output_columns` 还原草稿，保存仍走 `POST .../interfaces` + `overwrite: true`。

### 7.2 `GET /api/database-interfaces/summary` 追加

```json
{
  "connections": [
    { "connection": "onto_material", "total": 6,
      "by_mode": { "table": 3, "custom": 2, "script": 1 },
      "by_op":   { "query": 1, "create": 1, "update": 1, "delete": 0 } }
  ]
}
```

- `by_op` **只统计 `table` 模式**（否则事务接口会以 `op: query` 混进「查」的计数）；
- `total = by_mode.table + by_mode.custom + by_mode.script`；
- 前端卡片展示「N 个（查 a 增 b 改 c 删 d；事务 s）」，`s = by_mode.script`。

---

## 8. 前端类型同源（必须同批修改）

`frontend/src/api/database-connections.ts`：

```ts
export type OpMode = 'table' | 'custom' | 'script';

export interface ScriptStepInput {
  op: 'insert' | 'update' | 'delete' | 'query';
  statement: string;
  /** 写步骤必填（前端默认 1） */
  expect_affected?: number;
  /** 守卫查询必填（前端默认 1，0 表示必须不存在） */
  expect_rows?: number;
}

export interface OpInput {
  op: 'query' | 'create' | 'update' | 'delete';
  mode?: OpMode;              // 由 'table' | 'custom' 扩为三值
  // …既有 table / custom 字段保持不变…
  /** script：本次白名单（步骤涉及表的并集） */
  tables?: string[];
  /** script：接口入参（与 custom 共用 SqlParamDeclaration） */
  sql_params?: SqlParamDeclaration[];
  /** script：有序步骤 */
  steps?: ScriptStepInput[];
  /** script：输出步骤（1 起，缺省最后一步） */
  output_step?: number;
  /** script：输出列（输出步骤为 query 时必填） */
  output_columns?: SqlColumn[];
}

export interface DatabaseInterface {
  // …既有字段不变…
  /** 三种模式标识（恒返回） */
  mode: OpMode;
  /** 仅 script：步骤清单（详情展示用） */
  steps?: ScriptStepInput[];
}

export interface InterfaceSummaryItem {
  connection: string;
  total: number;
  /** 只统计 table 模式 */
  by_op: { query: number; create: number; update: number; delete: number };
  /** 三种模式计数（total = table + custom + script） */
  by_mode: { table: number; custom: number; script: number };
}
```

`InterfacePreview` / `InterfaceCreateResult` 不变（字段名与本节逐字一致，不得新增前端未消费字段）。
