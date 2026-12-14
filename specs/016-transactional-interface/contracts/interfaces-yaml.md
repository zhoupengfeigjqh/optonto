# 配置契约：`interfaces.yaml` 的 `mode: script`

**Feature**: `016-transactional-interface` | **Date**: 2026-12-13 | **上游**: [013 契约](../../013-database-interfaces/contracts/interfaces-yaml.md)

**位置**：`.data/business_interfaces/interfaces.yaml`（core 写，business-mcp 只读挂载）

**消费方**：`business-mcp`（`server.py` 启动时 `load_interface_decls` 一次性加载；`tools/list` 与 `tools/call` 均以此为准）

**产生方**：`core-backend/services/database_interfaces.py` 的 `_assemble()` script 分支；允许人工编辑，重启后生效

本文件只描述**新增部分**。顶层结构、条目字段（`name/title/description/sql/inputSchema/outputSchema/created_at/updated_at`）、
文件缺失=空清单、YAML 损坏=启动失败等口径与 013 完全一致，不重复。

---

## 1. 结构变化一览

| 位置 | 变化 |
|---|---|
| `sql.mode` | 枚举由 `table` / `custom` **扩展**为 `table` / `custom` / `script`（`decls.SQL_MODES`） |
| `sql.op` | script 下固定 `query`（仍是 `SQL_OPS` 的合法值，不新增 op）；**仅用于声明校验与列表投影，运行期分派只看 `mode`** |
| `sql.tables` / `sql.params` | script 复用（`tables` 为用户勾选的白名单；`params` 为接口入参） |
| `sql.steps` | **新增**：有序步骤数组，1..20 项 |
| `sql.output_step` / `sql.output_columns` | **新增**：输出步骤与输出列 |
| 其余键（`table` / `select` / `write` / `pk` / `statement` / `require_*`） | script 下**禁止出现**（出现即启动失败，避免两套语义并存） |

旧文件不含 `mode: script`，读取路径不变，**不需要迁移**；人工编辑时漏写 `mode` 仍按 `table` 处理。

---

## 2. script 条目示例

```yaml
tools:
  - name: tx_stock_in
    title: 入库事务
    description: 按 2 步顺序执行事务（连接 onto_material；涉及 inventory、purchase_record）。破坏性操作：任一步失败整体回滚。
    sql:
      connection: onto_material
      op: query            # 固定值
      mode: script
      tables: [inventory, purchase_record]
      params:
        - { name: materialId, type: string, required: true, description: 物料编号 }
        - { name: qty,        type: number, required: true, description: 数量 }
        - { name: orderId,    type: string, required: true, description: 单据编号 }
      steps:
        - op: update
          statement: 'UPDATE inventory SET available_quantity = available_quantity - :qty, consumed_quantity = consumed_quantity + :qty WHERE raw_material_id = :materialId AND available_quantity >= :qty'
          expect_affected: 1
        - op: update
          statement: "UPDATE purchase_record SET status = '已入库' WHERE purchase_order_id = :orderId AND status = '待入库'"
          expect_affected: 1
      output_step: 2
      output_columns:
        - { name: affected_rows, type: integer, description: 影响行数 }
    inputSchema:
      type: object
      properties:
        materialId: { type: string, description: 物料编号 }
        qty: { type: number, description: 数量 }
        orderId: { type: string, description: 单据编号 }
      required: [materialId, qty, orderId]
    outputSchema:            # 只描述 data；信封由 server 侧包装
      type: object
      properties:
        steps:
          type: array
          items:
            type: object
            properties:
              index: { type: integer }
              op: { type: string }
              affected_rows: { type: integer }
              rows: { type: integer }
              elapsed_ms: { type: integer }
        result:
          type: array
          items:
            type: object
            properties:
              affected_rows: { type: integer }
      required: [steps]
    created_at: '2026-12-13T10:00:00+00:00'
    updated_at: '2026-12-13T10:00:00+00:00'
```

---

## 3. `sql` 字段约束（script）

| 字段 | 必填 | 类型 | 约束 |
|---|---|---|---|
| `connection` | 是 | string | 必须存在于 `connections.json`（运行期解析） |
| `op` | 是 | `"query"` | 固定；其他值启动失败 |
| `mode` | 是 | `"script"` | `SQL_MODES` 新增值 |
| `tables` | 是 | string[] | 非空、去重保序；每条步骤语句涉及的表必须 ⊆ 此集合；**不校验表是否真实存在**（加载期不连库） |
| `params` | 是 | array | 可为 `[]`；`{name,type,required?,description?,format?,enum?}`；`type ∈ PARAM_TYPES` |
| `steps` | 是 | array | 1..20；至少一个 `insert/update/delete` |
| `steps[].op` | 是 | enum | `insert` / `update` / `delete` / `query` |
| `steps[].statement` | 是 | string | 非空、≤20000（`decls.MAX_STATEMENT_LEN`）、单条、无 DDL/`REPLACE` |
| `steps[].expect_affected` | 写步骤必填 | int | ≥0 |
| `steps[].expect_rows` | `query` 步骤必填 | int | ≥0；`0` 表示必须不存在 |
| `output_step` | 否 | int | 1..`len(steps)`，缺省 = 最后一步 |
| `output_columns` | 否 | array | `{name,type,description?}`；输出步骤为 `query` 时必填且非空；写步骤省略时生成 `affected_rows` 并显式落盘 |

`outputSchema` 的 `result.items.properties` 必须来自 `output_columns`；`steps` 项字段固定为
`index / op / affected_rows? / rows? / elapsed_ms`。

---

## 4. business-mcp 侧校验（`decls.py`）

`SQL_MODES` 加 `"script"`，`_validate_sql()` 在 `mode` 判定后**先分流到 `_validate_script_sql(sql, op)`**，
不进入 `_validate_custom_sql`，也不进入表模式分支：

| 校验点 | 失败即启动失败（`ValueError`，含条目名） |
|---|---|
| `op == "query"` | 否则 `mode=script 的 op 必须为 query` |
| `tables` 非空、元素为非空字符串 | 否则 `mode=script 的 tables 不能为空` |
| `params` 为数组，每项 `name` + `type ∈ PARAM_TYPES` | 复用 `_validate_custom_sql` 同款规则 |
| `steps` 为 1..20 的数组；每项含 `op/statement` | 否则逐条报错，文案带条目名 + 第几步 |
| 至少一个写步骤 | 否则 `事务至少需要一个写步骤` |
| 每步 `statement` 非空且 ≤20000；`op` ∈ 四值 | 同表 |
| 写步骤 `expect_affected` 存在且为 ≥0 整数 | 否则 `第 N 步：写步骤必须声明期望影响行数` |
| `query` 步骤 `expect_rows` 存在且为 ≥0 整数 | 否则 `第 N 步：守卫查询必须声明期望返回行数` |
| `output_step` 在范围内 | 同表 |
| `outputSchema.properties.result.items.properties` 非空（当输出步骤为 query） | 复用 `_validate_custom_output` 同款口径 |
| 不存在表模式/custom 专有键 | `mode=script 不得包含 table/select/write/pk/statement/require_any/require_all` |

**不在此层校验**：表是否存在、列是否存在、语句类型与 `op` 是否一致、参数是否都在 `params` 中——
这些需要 sqlglot 元数据解析，只在 core 创建期完成（见 `contracts/rest-api.md` §5）；**business-mcp 不引入
sqlglot**（零新增依赖），运行期只做「命名参数是否都有值」的文本级校验（缺值 → `400 param_invalid`，
零语句执行）。人工编辑绕过 core 造成的类型不一致，由数据库在第一步执行时以 `conflict`/`upstream_error`
表达并整体回滚，不会静默写入。

---

## 5. 运行期语义（business-mcp 必须实现）

入口：`server.handle_call_tool` → `_call_sql`（`:63-80`）现有实现固定走 `sql_exec.execute`；
新增分流：`sql.mode == "script"` → `tx_exec.execute(decl, arguments, config_dir)`，
**其余模式路径一字不改**（`sql_exec.py` 仅把私有原语改为从 `sql_common.py` 导入，行为不变）。

共用原语（`business-mcp/sql_common.py`，**禁止跨模块引用 `_` 私有名**）：
`Reject`、`classify_error(exc) -> (code | None, message)`、`bind_named_params(statement, arguments, optional) -> (sql, params)`、
`strip_nulls`、`short_error`、`ARGUMENT_ERRNOS` / `RETRYABLE_ERRNOS`。

执行序列（伪代码）：

```text
1  conn_info = resolve_connection(sql.connection)        # 缺连接 → RuntimeError（isError）
2  绑定全部步骤语句的 :name → %s 与参数值；缺值/未声明 → fail(400, param_invalid)，零语句执行
3  conn = connect(autocommit=False)
   SET SESSION innodb_lock_wait_timeout = 5
   SET SESSION max_execution_time = 30000               # MySQL 仅对只读语句生效
4  for i, step in enumerate(steps, 1):
5      cursor.execute(*bound[i])
6      写步骤：affected = cursor.rowcount；不符 expect_affected → 断言失败
7      query 步骤：rows = cursor.fetchall()；不符 expect_rows → 断言失败
8      记录 {index, op, affected_rows|rows, elapsed_ms}
9  取 output_step 的结果 → data.result
10 conn.commit()                                        # 提交阶段异常按 §6 归类（结果可能不确定）
11 异常路径：conn.rollback() → 按 §6 归类返回（带 step / rolled_back）
12 finally: cursor.close(); conn.close()
```

硬约束：

- 值一律参数化；`limit` / 标识符不得来自请求；
- 步骤间不共享结果、不读 `cursor.lastrowid` 回填后续步骤（FR-019）；
- `commit` 之前不得对外返回任何结果；
- 结果对象递归剔除 `null`（与既有 `strip_nulls` 同口径）。

---

## 6. 输出映射与失败语义

| 输出步骤类型 | `data` |
|---|---|
| 写步骤 | `{"steps": [...], "result": [{"affected_rows": n}]}` |
| 查询步骤 | `{"steps": [...], "result": [ ...行... ]}`（行数上限 500，超出截断并记 warning） |
| `output_columns` 未声明（写步骤） | `result` 元素为 `{"affected_rows": n}`（core 生成时显式落盘） |

`steps[]` 每项：`index`（1 起）、`op`、写步骤 `affected_rows` / 查询步骤 `rows`、`elapsed_ms`。

失败语义与 `contracts/tool-contract.md` §3 一致：`reason ∈ {assert_failed, conflict, lock_timeout,
connection_lost, upstream_error, param_invalid}`；事务开始后断开归 `connection_lost`（可重试，数据库隐式回滚），
**提交阶段**断开归 `upstream_error` 且 `rolled_back` 缺省——此时结果不确定，文案须提示核对。

---

## 7. 变更管理

| 操作 | 生效方式 |
|---|---|
| 页面创建/覆盖 | 写文件后重启 business-mcp（core 自动执行） |
| 人工编辑 | 保存后重启容器；YAML 或 script 校验失败 → **启动失败**，日志指出条目名与第几步 |
| 删除接口 | 沿用 013 的删除端点 + 重启 |
| 重新生成 | **不支持**（事务步骤不可由表结构推导），返回 400，需重新编辑并覆盖保存 |
