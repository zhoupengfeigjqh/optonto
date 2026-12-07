# 契约：数据库连接 REST API

**Feature**: `012-database-config` | **Date**: 2026-12-05

单一契约来源：本文件与 `frontend/src/api/database-connections.ts` 的类型**必须同源**（章程 VI）。响应**不含** `password`（FR-023）。错误体沿用平台既有格式 `{code, message, detail}`（`core-backend/main.py:99-140`），前端沿用 `frontend/src/api/http-error.ts` 的 `extractErrorMessage`，**不新增解析器**。

- 前缀：`/api/database-connections`；标签：`数据库配置`
- 平台级资源：无 `ontology_id`，不做归属校验（与 `/api/common-functions` 同构）
- 资源标识：`name`（路径参数，前端必须 `encodeURIComponent`）

## 端点一览

| 方法 | 路径 | 成功 | 用途 |
| :-- | :-- | :-- | :-- |
| GET | `/api/database-connections` | 200 | 连接清单（`public_view` 数组） |
| POST | `/api/database-connections` | 201 | 创建连接（落盘前真实验证连通 + 库存在） |
| PUT | `/api/database-connections/{name}` | 200 | 更新连接（密码留空 = 保留原值） |
| DELETE | `/api/database-connections/{name}` | 200 | 删除连接 |
| POST | `/api/database-connections/probe` | 200 | 用**请求体参数**测试连接并列出可选数据库（不落盘） |
| POST | `/api/database-connections/{name}/probe` | 200 | 用**已保存凭据**测试连接并列出可选数据库 |
| GET | `/api/database-connections/{name}/tables` | 200 | 该连接所指向数据库的表/视图清单 |
| GET | `/api/database-connections/{name}/tables/{table}/schema` | 200 | 单表结构（字段 / 索引 / DDL） |

> `POST /{name}/probe` 存在的理由：修改弹窗不回填密码（FR-017/FR-023），用户仍可能需要重新选库（FR-018），此时只能由后端用已保存凭据探测。

### 013 扩展（数据库接口，同一前缀）

同一前缀下由 `specs/013-database-interfaces/contracts/rest-api.md` 追加登记（该文件为唯一权威，此处只登记路径避免契约分叉）：

| 方法 | 路径 | 成功 | 用途 |
| :-- | :-- | :-- | :-- |
| GET | `/api/database-connections/{name}/interfaces` | 200 | 该连接下的接口列表（只读，不重启） |
| POST | `/api/database-connections/{name}/interfaces/preview` | 200 | 预览工具声明（不落盘） |
| POST | `/api/database-connections/{name}/interfaces` | 200 | 生成并落盘 + 重启 business-mcp |
| DELETE | `/api/database-connections/{name}/interfaces/{tool}` | 200 | 删除接口 + 重启 |
| POST | `/api/database-connections/{name}/interfaces/{tool}/regenerate` | 200 | 按当前表结构重新生成 + 重启 |
| GET | `/api/database-interfaces/summary` | 200 | 跨连接接口计数（一次汇总） |
| POST | `/api/database-connections/{name}/sql/validate` | 200 | 自定义 SQL 校验 |
| POST | `/api/database-connections/{name}/sql/probe` | 200 | 零行探测输出列 |
| POST | `/api/database-connections/{name}/sql/generate` | 200 | 自然语言生成 SQL（不保存） |
| POST | `/api/mcp/{service}/restart` | 200 | 固定服务重启并等待 `/health` 就绪 |

## 请求 / 响应

### GET `/api/database-connections`

```json
[
  {
    "name": "生产库",
    "db_type": "mysql",
    "host": "10.0.0.12",
    "port": 3306,
    "username": "readonly",
    "database": "onto_material",
    "allow_custom_sql": false,
    "created_at": "2026-12-05T02:10:00+00:00",
    "updated_at": "2026-12-05T02:10:00+00:00"
  }
]
```

无连接时返回 `[]`；清单文件缺失/损坏 → 同样返回 `[]`（降级，见 data-model §1）。**排序**：按 `created_at` 升序返回（稳定顺序，前端不再自行重排，避免刷新后卡片跳动）。

`allow_custom_sql`（013 追加）：是否允许在该连接上创建自定义 SQL 接口，**默认 `false`**；存量记录缺该字段时按 `false` 读（不自动补写，读取路径不写文件）。

### POST `/api/database-connections`

请求体（`ConnectionPayload`）：

```json
{ "db_type": "mysql", "name": "生产库", "host": "10.0.0.12", "port": 3306,
  "username": "readonly", "password": "******", "database": "onto_material",
  "allow_custom_sql": false }
```

`201` 响应体 = 该连接的 `public_view`（字段同上，**无 `password`**）。

### PUT `/api/database-connections/{name}`

请求体同 `ConnectionPayload`，差异：

- `password` 为**空串或缺省** → 沿用已保存密码（此时若其他连接参数未变，不触发连通验证）；
- **验证范围**：`host`/`port`/`username`/`password`/`database` 任一变更 → 服务端 MUST 用变更后的参数重新验证连通性与目标库存在，失败则 400/502/504 且不落盘；**仅 `name` 变更 → 不触发连通验证**（FR-018，目标库下线时也允许改名）；
- `name` 可与路径不同（改名）；改名后资源标识随之改变。
- `allow_custom_sql`（013）：缺省表示沿用原值；显式 `true`/`false` 才切换。开启前建议提示「使用只读账号」。

`200` 响应体 = 更新后的 `public_view`。

**改名级联（013）**：改名成功后 MUST 把该连接下所有接口的 `sql.connection` 一并改为新名（否则接口指向不存在的连接）；级联**不重启** business-mcp（工具名与 schema 未变）。

### DELETE `/api/database-connections/{name}`

```json
{ "name": "生产库", "message": "已删除数据库连接「生产库」",
  "interfaces_removed": 3,
  "restart": { "service": "business", "running": true, "message": "business-mcp 已重启并就绪" } }
```

**级联（013）**：删除连接 MUST 同时删除该连接下的全部接口；`interfaces_removed > 0` 时重启 business-mcp 并返回 `restart`（键缺省表示未重启）；重启失败**不回滚**（连接已删、接口已移除），`running=false` + 可读原因。

### POST `/api/database-connections/probe`

请求体（`ProbePayload`）：

```json
{ "db_type": "mysql", "host": "10.0.0.12", "port": 3306, "username": "readonly", "password": "******" }
```

```json
{ "databases": ["onto_material", "mes"] }
```

已剔除 `information_schema` / `performance_schema` / `mysql` / `sys`。**不落盘、不产生任何记录**（对应 FR-008 的「测试」按钮）。

### POST `/api/database-connections/{name}/probe`

无请求体（忽略 body）；使用已保存的 `host` / `port` / `username` / `password` 探测，响应同上。

### GET `/api/database-connections/{name}/tables`

```json
{
  "database": "onto_material",
  "tables": [
    { "name": "purchase_order", "type": "BASE TABLE", "comment": "采购订单" },
    { "name": "v_order_summary", "type": "VIEW", "comment": "" }
  ]
}
```

按 `name` 升序；无表 → `"tables": []`。

### GET `/api/database-connections/{name}/tables/{table}/schema`

```json
{
  "database": "onto_material",
  "table": "purchase_order",
  "type": "BASE TABLE",
  "comment": "采购订单",
  "columns": [
    { "name": "id", "data_type": "bigint", "column_type": "bigint unsigned", "nullable": false,
      "column_default": null, "column_key": "PRI", "auto_increment": true, "comment": "主键", "position": 1 }
  ],
  "indexes": [
    { "name": "PRIMARY", "unique": true, "columns": ["id"] }
  ],
  "ddl": "CREATE TABLE `purchase_order` (\n  `id` bigint unsigned NOT NULL AUTO_INCREMENT,\n  ...\n)"
}
```

字段与索引的完整口径见 [table-schema.md](./table-schema.md)。表名必须在本次表清单白名单内，否则 404（research D9）。

## 错误分类（FR-021）

所有失败一律返回 `{code, message, detail}`，`message` 为可区分的中文文案：

| 场景 | HTTP | 领域异常 | `message` 示例 |
| :-- | :-- | :-- | :-- |
| 参数缺失 / 非法（必填、端口越界、名称非法、类型不支持） | 400 | `InvalidInputError` | `端口必须是 1–65535 的整数` |
| 连接名重复 | 400 | `ConflictError` | `数据库连接名称已存在` |
| 认证失败（用户名/密码错、无该库权限） | 400 | `InvalidInputError` | `数据库认证失败：用户名或密码错误` |
| 目标数据库不存在 | 400 | `InvalidInputError` | `目标数据库不存在：onto_material` |
| 连接不存在 / 表不存在 | 404 | `NotFoundError` | `数据库连接不存在` / `数据表不存在：t_x` |
| 地址或端口不可达、连接被拒 | 502 | `UpstreamUnavailableError` | `数据库 不可达（10.0.0.12:3306），请确认服务已启动` |
| 超时（建连或整段操作超过 10 秒） | 504 | `UpstreamTimeoutError` | `数据库 响应超时` |
| 其它驱动错误 | 502 | `ServiceUnavailableError` | `数据库操作失败：<简短原因>` |
| 未预期异常 | 500 | 兜底处理器 | `服务器内部错误` |

约束：

- 接口层 MUST NOT `raise HTTPException`（章程 VI）；状态码语义只在 `errors.py` + `main.py` 全局处理器。
- 上游（MySQL）失败 MUST NOT 以 2xx + 失败体掩盖。
- 错误 `message` MUST NOT 包含密码或完整连接串。

## 前端类型同源（`frontend/src/api/database-connections.ts`）

```ts
export type DbType = 'mysql';

export interface DatabaseConnection {          // 响应：不含 password
  name: string;
  /** 响应按 string 收：卡片只按该字段原样展示，新增类型不要求改前端（FR-006） */
  db_type: string;
  host: string; port: number;
  username: string; database: string;
  created_at: string; updated_at: string;
}

export interface ConnectionPayload {           // 创建/更新请求
  db_type: DbType; name: string; host: string; port: number;
  username: string; password: string; database: string;
}

export interface ProbePayload { db_type: DbType; host: string; port: number; username: string; password: string; }
export interface ProbeResult { databases: string[]; }
export interface TableInfo { name: string; type: 'BASE TABLE' | 'VIEW'; comment: string; }
export interface TableList { database: string; tables: TableInfo[]; }
export interface ColumnInfo { name: string; data_type: string; column_type: string; nullable: boolean;
  column_default: string | null; column_key: '' | 'PRI' | 'UNI' | 'MUL'; auto_increment: boolean;
  comment: string; position: number; }
export interface IndexInfo { name: string; unique: boolean; columns: string[]; }
export interface TableSchema { database: string; table: string; type: 'BASE TABLE' | 'VIEW'; comment: string;
  columns: ColumnInfo[]; indexes: IndexInfo[]; ddl: string; }
```

函数：`listDatabaseConnections` / `createDatabaseConnection` / `updateDatabaseConnection` / `deleteDatabaseConnection` / `probeConnection` / `probeSavedConnection` / `listTables` / `getTableSchema`（全部走既有 `request<T>`，路径参数 `encodeURIComponent`）。

## 不在本契约范围

- 不与接口映射 / MCP 发布 / 数据引擎执行链路打通（FR-024）。
- 不提供任何写库、改表、执行 SQL 的端点（FR-016）。
- 不提供 SSL / SSH 隧道 / 云 IAM 认证参数（spec Assumptions）。
- 不返回密码、不返回连接串（FR-023）。
