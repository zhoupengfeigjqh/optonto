# Phase 1 数据模型：数据库接口 · 事务接口（`mode: script`）

**日期**：2026-12-13 | **输入**：[spec.md](./spec.md) · [research.md](./research.md)

事务接口是「数据库接口」的第三种 `mode`，与 `table` / `custom` 共用同一份落盘文件
（`.data/business_interfaces/interfaces.yaml`）与同一套对外信封。**三种模式同权**：
一个接口 = 一个工具 = 一次调用 = 一个信封。

---

## 1. 落盘声明（`sql` 节）

```yaml
- name: tx_stock_out
  title: 出库事务
  description: 按 3 步顺序执行事务（连接 onto_material；涉及 inventory、purchase_record）。破坏性操作：任一步失败整体回滚。
  sql:
    connection: onto_material
    mode: script          # 新增：table / custom / script
    op: query             # 固定值：满足声明校验与列表投影，运行期分派只看 mode
    tables:               # 本次涉及的表（用户勾选，即白名单）
      - inventory
      - purchase_record
    params:
      - { name: materialId, type: string, required: true, title: 物料编号 }
      - { name: qty,        type: number, required: true, title: 数量 }
      - { name: orderId,    type: string, required: true, title: 单据编号 }
    steps:
      - op: update
        statement: 'UPDATE inventory SET available_quantity = available_quantity - :qty WHERE raw_material_id = :materialId AND available_quantity >= :qty'
        expect_affected: 1
      - op: update
        statement: "UPDATE purchase_record SET status = '已入库' WHERE purchase_order_id = :orderId AND status = '待入库'"
        expect_affected: 1
    output_step: 2
    output_columns:
      - { name: affected_rows, type: integer }
  inputSchema: { ... }      # 由 params_input_schema 生成
  outputSchema: { ... }     # 由 script_output_schema 生成
```

### 1.1 `sql` 字段

| 字段 | 必填 | 取值 / 约束 | 说明 |
|---|---|---|---|
| `connection` | 是 | 已有连接名 | 与另两种模式同口径 |
| `mode` | 是 | `script` | 新增值；`table` / `custom` 行为不变 |
| `op` | 是 | 固定 `query` | 仅用于 `decls` 声明校验与列表投影；**运行期分派只看 `mode`**（`server._call_sql`） |
| `tables` | 是 | 非空字符串数组，去重保序 | 用户勾选的表，同时是步骤语句的**表白名单**；创建期只做「语句涉及表 ⊆ tables」，不连库 |
| `params` | 是 | 数组，可为空 | 统一入参，所有步骤共用 |
| `steps` | 是 | 1..20 项 | 有序执行；至少 1 个写步骤 |
| `output_step` | 否 | 1..`len(steps)` | 缺省 = 最后一步 |
| `output_columns` | 否 | 手工声明 | 省略时按输出步骤类型取默认：写步骤 → `[{name: affected_rows, type: integer}]`；查询步骤 → **必填** |

### 1.2 `steps[]` 字段

| 字段 | 必填 | 取值 / 约束 | 说明 |
|---|---|---|---|
| `op` | 是 | `insert` / `update` / `delete` / `query` | `query` 仅作守卫，不能作为唯一写步骤 |
| `statement` | 是 | 单条 SQL，≤20000 字符 | 禁止 DDL、`REPLACE INTO`、多语句、存储过程 |
| `expect_affected` | 写步骤必填 | 整数 ≥0 | 实际受影响行数不符 → `assert_failed` |
| `expect_rows` | `query` 步骤必填 | 整数 ≥0 | 实际返回行数不符 → `assert_failed`；`0` 表示「必须不存在」 |

**不做隐式缺省**：漏填即创建期拒绝，避免「守卫形同虚设」与「多行守卫被默认值误判」。

### 1.3 不变式

1. 至少一个写步骤（`insert/update/delete`）。
2. 所有 `statement` 里的命名参数必须出现在 `params` 中；未被使用的声明参数**不报错**（单向校验）。
3. 所有语句涉及的表必须 ∈ `tables`；`tables` 由用户勾选，创建期**不校验表是否真实存在**（创建不连库）。
4. `output_step` 指向写步骤时 `output_columns` 可省略（等价于 `affected_rows/integer`）；指向查询步时必须手工声明非空列。
5. 步骤之间不引用彼此的结果（FR-019），声明结构中**没有**结果映射字段。
6. `steps[].op` 与语句类型必须一致（`insert`↔`INSERT`、`update`↔`UPDATE`、`delete`↔`DELETE`、`query`↔`SELECT/WITH`），由 sqlglot 解析判定。

---

## 2. 创建请求（REST）

```jsonc
POST /api/database-connections/{connection}/interfaces
{
  "ops": [{
    "mode": "script",
    "op": "query",
    "tool_name": "tx_stock_out",
    "title": "出库事务",
    "tables": ["inventory", "purchase_record"],
    "sql_params": [{"name": "materialId", "type": "string", "required": true}],
    "steps": [
      {"op": "update", "statement": "...", "expect_affected": 1},
      {"op": "update", "statement": "...", "expect_affected": 1}
    ],
    "output_step": 2,
    "output_columns": [{"name": "affected_rows", "type": "integer"}]
  }],
  "overwrite": false
}
```

- 与 `custom` 一样走既有创建端点，`_assemble()` 按 `mode` 分流（`core-backend/services/database_interfaces.py:172-208`）；
- 去重键为 `(mode, op)`，因此「表查询」与「事务接口」同批提交不算重复；`mode=script` 至多一项；
- 预览端点 `POST .../interfaces/preview` 复用同一份构建逻辑，只返回声明与告警，不落盘、不重启；
- 事务接口的入口渲染与创建**都受连接的 `allow_custom_sql` 约束**（该开关语义为「允许手写 SQL」）。

---

## 3. 执行结果

### 3.1 成功

```json
{
  "success": true,
  "data": {
    "steps": [
      {"index": 1, "op": "update", "affected_rows": 1, "elapsed_ms": 3},
      {"index": 2, "op": "update", "affected_rows": 1, "elapsed_ms": 2}
    ],
    "result": [{"affected_rows": 1}]
  },
  "error": null
}
```

### 3.2 失败（除参数校验与「提交结果不确定」外，任何失败均已回滚）

```json
{
  "success": false,
  "data": null,
  "error": {
    "code": "400",
    "reason": "assert_failed",
    "message": "第 2 步期望影响 1 行，实际 0 行（条件不满足）",
    "step": 2,
    "rolled_back": true,
    "retryable": false
  }
}
```

`code` 沿用 business-mcp 既有口径（**状态码字符串**，见 `sql_common.classify_error` 返回的 400/409）；
`reason` 是机器可读分类，供前端与映射层区分「条件不满足」与「系统故障」：

| `reason` | `code` | 触发 | `rolled_back` | 可重试 |
|---|---|---|---|---|
| `assert_failed` | `400` | `expect_affected` / `expect_rows` 不符 | `true` | 否 |
| `conflict` | `409` | 唯一键、外键等约束冲突（`IntegrityError`） | `true` | 否 |
| `lock_timeout` | `503` | 锁等待超时 / 死锁（errno 1205 / 1213） | `true` | 是 |
| `connection_lost` | `503` | 事务已开始后连接断开（errno 2006 / 2013 等） | `true`（数据库隐式回滚未提交事务） | 是 |
| `upstream_error` | `500` | 其他 SQL 执行错误、语句超时 | `true` | 否 |
| `upstream_error` | `500` | **提交阶段**断连 | **未知**（`rolled_back` 省略） | 否 |
| `param_invalid` | `400` | 参数缺失、类型不符、引用未声明参数（执行前） | `false` | 否 |

`step` 为 1 起的步骤序号；`param_invalid` 时省略。提交阶段断连必须在 `message` 中明示「提交结果不确定，请核对数据」。

---

## 4. 校验矩阵

| 阶段 | 校验点 | 失败反馈 |
|---|---|---|
| **创建期（core）** | 连接 `allow_custom_sql` 已开启、`mode` 合法、`steps` 1..20、至少一个写步骤、每步 `op` 合法且与语句类型一致、每步仅一条语句（sqlglot）、禁止 DDL/`REPLACE`、表 ⊆ `tables`、语句参数 ⊆ `params`、`expect_affected`（写）/`expect_rows`（守卫）必填且为非负整数、`output_step` 合法、查询步有 `output_columns` | 400，文案指出第几步、哪个字段 |
| **加载期（business-mcp）** | 声明结构完整（含禁止混入表模式/custom 专有键）、`outputSchema.result.items.properties` 非空 | 启动失败，日志指出条目名与第几步 |
| **执行前（business-mcp）** | 必填参数齐全、类型可转换、语句 `:name` 全部有值（绑定在开事务前完成） | 400 `param_invalid`，**零步骤执行** |
| **执行中** | 每步受影响/返回行数与 `expect` 比对；SQL 异常按 errno 分类；总超时 60s、锁等待 5s、只读语句 30s | 见 §3.2，全部回滚（提交阶段断连除外） |

---

## 5. 列表与汇总口径（FR-016 / FR-020）

| 出口 | 字段 | 说明 |
|---|---|---|
| `GET /api/database-connections/{name}/interfaces` 条目 | `mode` | 恒返回 `table` / `custom` / `script`；前端据此选择详情渲染 |
| 同上 | `steps` | **仅 script** 返回：`[{op, statement, expect_affected?, expect_rows?}]`；供详情展示 |
| `GET /api/database-interfaces/summary` | `by_mode` | `{table, custom, script}` 计数 |
| 同上 | `by_op` | **只统计 `table` 模式**（query/create/update/delete），避免事务接口被计为查询 |

`output_count` 对 script 只统计 `outputSchema.properties.result.items.properties`（`steps` 不计入输出列数）。

---

## 6. 与既有模型的关系

| 既有 | 关系 |
|---|---|
| `table` 模式 | 完全不受影响：`_assemble` 新分支在 `_is_custom_op` 之外再识别 `mode=script` |
| `custom` 模式 | 完全不受影响：仍只读单条 SELECT、仍被包成 `SELECT * FROM (...) LIMIT 500` |
| `interfaces.yaml` | 同一文件、同一原子写；旧文件无 `mode: script`，读取按既有逻辑，不需要迁移 |
| 列表/汇总契约（013） | **新增可选字段** `mode` / `steps` / `by_mode`，属向后兼容扩展；前端同批消费 |
| MCP 工具契约 | 一个事务接口 = 一个工具、一次调用、一个信封；参数与结果结构复用既有约定 |
| 执行原语 | 异常分类与命名参数绑定收口在 `business-mcp/sql_common.py`，`sql_exec` 与 `tx_exec` 共用同一实现 |
