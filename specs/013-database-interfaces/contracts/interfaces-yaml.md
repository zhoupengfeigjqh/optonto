# 配置契约：`interfaces.yaml`

**Feature**: `013-database-interfaces` | **Date**: 2026-12-06

**位置**：`.data/business_interfaces/interfaces.yaml`（core 写，business-mcp 只读挂载）

**消费方**：business-mcp（启动时加载；`tools/list` 与 `tools/call` 均以此为准）

**产生方**：core `services/database_interfaces.py`（页面创建）；允许人工编辑，重启后生效

---

## 1. 顶层结构

```yaml
tools:            # 必须为数组；缺失或空数组 = 空工具清单
  - name: ...
```

- 文件缺失 → 空清单；
- 文件存在但 YAML 损坏 → 启动失败；
- `tools` 不是数组 → 启动失败；
- 空文件（0 字节）→ 空清单。

---

## 2. 条目字段

| 字段 | 必填 | 类型 | 约束 |
|---|---|---|---|
| `name` | 是 | string | `^[a-zA-Z_][a-zA-Z0-9_]*$`；全局唯一 |
| `title` | 是 | string | 非空；协议 `Tool.title` |
| `description` | 是 | string | 非空；写操作须含“破坏性”字样 |
| `sql` | 是 | object | 见 §2.1 |
| `inputSchema` | 是 | object | 标准 JSON Schema；`type: object` |
| `outputSchema` | 是 | object | 只描述 `data`；禁止 `success`/`data`/`error` 包装 |
| `created_at` | 否 | string | 平台写入；人工可不填 |
| `updated_at` | 否 | string | 同上 |

### 2.1 `sql` 字段

| 字段 | 必填 | 类型 | 约束 |
|---|---|---|---|
| `connection` | 是 | string | 必须存在于 `connections.json` |
| `op` | 是 | enum | `query` / `create` / `update` / `delete` |
| `table` | 是 | string | 生成时已校验；运行期直接使用（不再查元数据） |
| `select` | 条件 | string[] | `query` 必填非空；`create` 可空 |
| `write` | 条件 | string[] | `create` / `update` 必填非空 |
| `where` | 否 | string[] | 仅 `query` 使用；可空（无条件查询） |
| `require_all` | 否 | string[] | 仅 `query`；`where` 子集，全部必传（对应 `inputSchema.required`），与 `require_any` 互斥 |
| `require_any` | 否 | string[] | `query`：`where` 子集且 ≥2 个；`mode: custom`：`params[].name` 的子集且 ≥2 个。至少传一个（对应 `inputSchema.anyOf`）；运行期一个都没传返回 400。自定义 SQL 下未传的可选参数按 `NULL` 绑定 |
| `pk` | 条件 | string[] | `update` / `delete` 必填；`create` 回读定位 |
| `mode` | 否 | enum | `table`（默认）/ `custom` / `script`（016 扩展，见 `specs/016-transactional-interface/contracts/interfaces-yaml.md`） |
| `tables` | 条件 | string[] | `custom` 必填；本次可用表/视图，同时作为表白名单 |
| `statement` | 条件 | string | `custom` 必填；单条 `SELECT` / `WITH ... SELECT`；≤20000 字符 |
| `params` | 条件 | array | `custom` 使用；`{name,type,required,description?,format?,enum?}` |

**按操作的最小合法组合**：

```yaml
# query
sql: { connection: c, op: query,  table: t, select: [a, b], where: [a] }
# query + 至少传一个（a / b 二选一，inputSchema 生成 anyOf）
sql: { connection: c, op: query,  table: t, select: [a, b], where: [a, b], require_any: [a, b] }
# create
sql: { connection: c, op: create, table: t, write: [a, b], select: [id], pk: [id] }
# update
sql: { connection: c, op: update, table: t, write: [b], pk: [id] }
# delete
sql: { connection: c, op: delete, table: t, pk: [id] }

# custom（仅查询）
sql:
  connection: c
  op: query
  mode: custom
  tables: [t1, t2]
  statement: 'SELECT a, SUM(b) AS total FROM t1 JOIN t2 ON t2.id = t1.id WHERE a >= :from GROUP BY a'
  params:
    - { name: from, type: string, format: date, required: true, description: 起始日期 }

# custom + 至少传一个（from / to 二选一；未传的参数按 NULL 绑定，语句里写 :from IS NULL OR ...）
sql:
  connection: c
  op: query
  mode: custom
  tables: [t1]
  statement: 'SELECT a FROM t1 WHERE (:from IS NULL OR a >= :from) AND (:to IS NULL OR a <= :to)'
  params:
    - { name: from, type: string }
    - { name: to, type: string }
  require_any: [from, to]
```

---

## 3. 完整示例

```yaml
tools:
  - name: query_purchase_records
    title: 查询采购记录
    description: 查询 purchase_record（连接 onto_material）；过滤条件均可选，默认返回 100 行。
    sql:
      connection: onto_material
      op: query
      table: purchase_record
      select: [purchaseOrderId, rawMaterialId, rawMaterialName, arrivalQuantity, purchaseTime, status]
      where: [purchaseOrderId, rawMaterialId, rawMaterialName]
      pk: [purchaseOrderId]
      write: []
    inputSchema:
      type: object
      properties:
        purchaseOrderId: { type: string, description: 采购单号 }
        rawMaterialId: { type: string, description: 原材料编号 }
        rawMaterialName: { type: string, description: 原材料名称 }
        limit: { type: integer, minimum: 1, maximum: 500, default: 100 }
        offset: { type: integer, minimum: 0, default: 0 }
    outputSchema:
      type: object
      properties:
        result:
          type: array
          items:
            type: object
            properties:
              purchaseOrderId: { type: string, description: 采购单号 }
              rawMaterialId: { type: string, description: 原材料编号 }
              rawMaterialName: { type: string, description: 原材料名称 }
              arrivalQuantity: { type: integer, description: 计划到位数量 }
              purchaseTime: { type: string, format: date, description: 采购日期 }
              status: { type: string, description: 状态 }
      required: [result]
    created_at: '2026-12-06T10:00:00+00:00'
    updated_at: '2026-12-06T10:00:00+00:00'

  - name: create_purchase_record
    title: 新增采购记录
    description: 向 purchase_record 插入一行（连接 onto_material）。破坏性操作：会写入业务数据。
    sql:
      connection: onto_material
      op: create
      table: purchase_record
      write: [rawMaterialId, rawMaterialName, unit, arrivalTime, arrivalQuantity, supplierName]
      select: [purchaseOrderId, rawMaterialId, rawMaterialName, arrivalQuantity, status]
      pk: [id]
      where: []
    inputSchema:
      type: object
      properties:
        rawMaterialId: { type: string, description: 原材料编号 }
        rawMaterialName: { type: string, description: 原材料名称 }
        unit: { type: string, description: 计量单位 }
        arrivalTime: { type: string, format: date, description: 到位日期 }
        arrivalQuantity: { type: integer, description: 计划到位数量 }
        supplierName: { type: string, description: 供应商名称 }
      required: [rawMaterialId, rawMaterialName, unit, arrivalTime, arrivalQuantity, supplierName]
    outputSchema:
      type: object
      properties:
        result:
          type: array
          items:
            type: object
            properties:
              purchaseOrderId: { type: string }
              rawMaterialId: { type: string }
              rawMaterialName: { type: string }
              arrivalQuantity: { type: integer }
              status: { type: string }
      required: [result]

  - name: query_purchase_summary
    title: 采购汇总（自定义 SQL）
    description: 按日期与原材料汇总采购量（连接 onto_material）；自定义 SQL 查询。
    sql:
      connection: onto_material
      op: query
      mode: custom
      tables: [purchase_record]
      statement: |
        SELECT raw_material_name,
               SUM(arrival_quantity) AS qty,
               COUNT(*)              AS order_count
        FROM purchase_record
        WHERE purchase_time >= :startDate
          AND (:keyword IS NULL OR raw_material_name LIKE CONCAT('%', :keyword, '%'))
        GROUP BY raw_material_name
        ORDER BY qty DESC
      params:
        - { name: startDate, type: string, format: date, required: true, description: 起始日期 }
        - { name: keyword,   type: string, required: false, description: 原材料关键字 }
    inputSchema:
      type: object
      properties:
        startDate: { type: string, format: date, description: 起始日期 }
        keyword: { type: string, description: 原材料关键字 }
      required: [startDate]
    outputSchema:
      type: object
      properties:
        result:
          type: array
          items:
            type: object
            properties:
              raw_material_name: { type: string }
              qty: { type: integer }
              order_count: { type: integer }
      required: [result]
```

---

## 4. 运行期语义（business-mcp 必须实现）

### 4.1 参数来源

- 连接参数：从 `BUSINESS_CONFIG_DIR/database/connections.json` 按 `sql.connection` 查找；
- 找不到连接 → 抛错（`isError`），文案：“业务连接不存在：xxx”。

### 4.2 SQL 拼装

| 操作 | 语句 | 参数 |
|---|---|---|
| `query` | `SELECT <select...> FROM <table> [WHERE a=%s AND b=%s] [LIMIT %s] [OFFSET %s]` | 过滤值（非 None）+ limit/offset |
| `create` | `INSERT INTO <table> (<write...>) VALUES (%s...)` | 写入值（必填校验） |
| `update` | `UPDATE <table> SET a=%s, b=%s WHERE <pk>=%s` | 写值 + 主键 |
| `delete` | `DELETE FROM <table> WHERE <pk>=%s` | 主键 |
| `custom` | 直接执行 `statement`（把 `:name` 转为驱动占位符） | 按 `params` 名取值；同名参数多次出现则按位置重复绑定 |

硬约束：

- 表名/列名只能来自声明（生成时已白名单），并做反引号转义；禁止使用请求参数拼标识符；
- 值一律参数化；`limit`/`offset` 取整且 `limit ≤ 500`；
- `update` 的 SET 为空 → 业务失败（`success=false`）；
- `delete`/`update` 的 WHERE 为空 → 拒绝执行（防止全表）；
- 单语句执行，禁止多语句与 DDL。
- `sql.mode = script` **不经过本表拼装**：由 `business-mcp/tx_exec.py` 在单连接显式事务内按 `steps` 顺序执行
  （016 契约 `specs/016-transactional-interface/contracts/interfaces-yaml.md` §5）。

### 4.3 返回映射

| 情况 | 输出 |
|---|---|
| 成功（query） | `ok({result: rows})`，`rows` 为对象数组；行数超上限时按上限返回 |
| 成功（custom） | `ok({result: rows})`；外层强制 `LIMIT 500`，超时 60s |
| 成功（create，select 非空） | 按 `lastrowid` 或传入 `pk` 回读，`ok({result: [row]})` |
| 成功（create，select 为空） | `ok({affected_rows: n})` |
| 成功（update/delete） | `ok({affected_rows: n})`，0 行不算错误 |
| 业务拒绝（唯一键冲突、NOT NULL 违反） | `fail(code, message)`，不重试 |
| 数据库不可达 / 超时 / 认证失败 | 抛 `RuntimeError` → MCP `isError`，可重试 |

### 4.4 NULL 处理

结果对象递归剔除 `null` 字段（与既有 business-mcp 口径一致）；数组元素同样处理。

---

## 5. 变更管理

| 操作 | 生效方式 |
|---|---|
| 页面创建/删除 | 写文件后重启 business-mcp（core 自动执行） |
| 人工编辑 | 保存后重启容器（`docker compose restart optonto-business-mcp` 或页面启停） |
| 表结构变更 | 页面「重新生成」覆盖 schema 后重启 |
| 清空接口 | 文件改为 `tools: []` 后重启（服务仍可启动） |
