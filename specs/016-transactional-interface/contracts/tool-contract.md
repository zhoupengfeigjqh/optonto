# MCP 工具契约：事务接口（`mode: script`）

**Feature**: `016-transactional-interface` | **Date**: 2026-12-13 | **上游**: [013 契约 · 运行期](../../013-database-interfaces/contracts/interfaces-yaml.md#4-运行期语义business-mcp-必须实现)

一个事务接口 = **一个工具、一次调用、一个信封**（FR-012）。调用方不感知步骤拆分，
只提供一份参数、拿到一份结果。

---

## 1. `tools/list`

| 字段 | 要求 |
|---|---|
| `name` | 与 `interfaces.yaml` 一致；`^[a-zA-Z_][a-zA-Z0-9_]*$`，全局唯一 |
| `title` | 条目 `title`；缺省「自定义事务」 |
| `description` | 必须同时含「事务」与「破坏性」；由 core 生成：`按 N 步顺序执行事务（连接 x；涉及 a、b）。破坏性操作：任一步失败整体回滚。` |
| `inputSchema` | 配置层 `inputSchema` 原样（= `params_input_schema(sql.params)`）；**不含** `limit` / `offset` |
| `outputSchema` | 配置层 `outputSchema`（描述 `data`）经 `data_schema_to_output_schema()` 包成
`{success, data, error}`，`data.type` 补 `null`（业务失败时 `data` 为 `null`） |

`outputSchema.properties.data` 形状：

```json
{
  "type": "object",
  "properties": {
    "steps": {
      "type": "array",
      "items": {
        "type": "object",
        "properties": {
          "index": { "type": "integer" },
          "op": { "type": "string" },
          "affected_rows": { "type": "integer" },
          "rows": { "type": "integer" },
          "elapsed_ms": { "type": "integer" }
        },
        "required": ["index", "op", "elapsed_ms"]
      }
    },
    "result": { "type": "array", "items": { "type": "object" } }
  },
  "required": ["steps"]
}
```

`result` 恒存在（写步骤缺省为 `affected_rows`，查询步骤为实际行）；`affected_rows` 与 `rows` 互斥。
MCP SDK 会按 `outputSchema` 校验 `structuredContent`，因此 `elapsed_ms` 取整（`round()`），
`affected_rows`/`rows` 不得写成字符串。

**消费者**：`steps` 供映射页连接测试与后续审计展示；`result` 供输出映射（`data.result[*].…`）。

---

## 2. `tools/call` 成功

```json
{
  "success": true,
  "data": {
    "steps": [
      { "index": 1, "op": "update", "affected_rows": 1, "elapsed_ms": 3 },
      { "index": 2, "op": "update", "affected_rows": 1, "elapsed_ms": 2 }
    ],
    "result": [{ "affected_rows": 1 }]
  },
  "error": null
}
```

- 全部步骤成功后**一次 `commit`**，`data` 才生成；提交失败按 §3 归类；
- `data.steps` 含每一步摘要（`index` 1 起），供展示与审计（FR-009）；
- 未出现在 `output_columns` 的字段不返回（契约不写无消费者字段）。

## 3. `tools/call` 失败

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

| 字段 | 说明 | 消费者 |
|---|---|---|
| `code` | 状态码字符串，沿用 `sql_common.classify_error` 口径（`400` / `409` / `503` / `500`） | 映射层/前端分类 |
| `reason` | `assert_failed` / `conflict` / `lock_timeout` / `connection_lost` / `upstream_error` / `param_invalid` | 连接测试展示与重试判定 |
| `step` | 失败步骤序号（1 起）；`param_invalid` 时省略 | 前端展示「第 N 步」 |
| `rolled_back` | `true` = 已回滚（含数据库隐式回滚）；`false` = 未开始执行；提交或回滚未确认时省略 | 仅在值为 true 时展示「已回滚」 |
| `retryable` | `lock_timeout` / `connection_lost` 为 `true` | 调用方是否重试 |

| `reason` | `code` | `rolled_back` | `retryable` | 触发 |
|---|---|---|---|---|
| `assert_failed` | `400` | `true` | 否 | 期望行数不符 |
| `conflict` | `409` | `true` | 否 | 唯一键 / 外键冲突 |
| `lock_timeout` | `503` | `true` | 是 | 1205 / 1213 |
| `connection_lost` | `503` | `true` | 是 | 事务已开始后断连（2006 / 2013 等） |
| `upstream_error` | `500` | `true` | 否 | 其他 SQL 错误、语句超时 |
| `upstream_error` | `500` | 省略 | 否 | 提交阶段断连或回滚未确认，提示核对数据 |
| `param_invalid` | `400` | `false` | 否 | 参数缺失/类型不符（执行前，零语句） |

`error` 追加字段不破坏信封识别（`envelope.is_envelope` 只校验顶层 `success`/`data`），
目标侧映射与前端解包逻辑无需改动。

整次调用共享一个基于单调时钟的期限。工作线程在各步骤前与提交前检查期限。未进入提交阶段时，超时禁止后续提交，已开始的事务在数据库操作返回后回滚。已进入提交阶段但未收到确认时，调用方应先核对数据，不能盲目重试。

本地集成验证可在安装了 core 和 business-mcp 依赖的环境中运行 `python scripts/check_transaction_mysql.py`。需要 Docker 和本地 `mysql:8.0` 镜像。脚本使用临时配置、回环端口及一次性数据库，验证 MCP 输入输出映射、正常提交、行数断言失败和跨步骤超时回滚。

### 3.1 `isError` 与信封的边界（明确口径）

| 情形 | 出口 |
|---|---|
| 参数缺失/类型不符、断言失败、约束冲突、SQL 执行错误、语句超时、事务中途断连、提交失败/提交结果不确定 | `success=false` 信封（**带** `step` 与 `rolled_back`/`reason`），进程不抛错 |
| 连接名不存在、连接在**开始前**即不可达（`InterfaceError` / 2002/2003 等）、总超时 60s 被 `asyncio.wait_for` 取消 | 抛 `RuntimeError` → MCP `isError`（可重试），**无信封** |

理由：章程 VI「上游失败不得 2xx 掩盖」；一旦事务已开启，必须让调用方拿到「第几步、是否已回滚」，
此时用信封表达才是有效信息。事务开始前失败没有步骤可指，按既有可重试故障处理。

**总超时**由 `server._call_sql` 的 `asyncio.wait_for(..., timeout=MCP_CALL_TIMEOUT_S)`（60s）兜底——
`tx_exec` 自身不叠加第二个总超时。被取消时 `finally` 仍须 `rollback()` + `close()`，
因此事务主体写成 `try/except BaseException: rollback; raise`。

---

## 4. 超时与锁

| 层级 | 值 | 设置方式 | 备注 |
|---|---|---|---|
| 总调用 | 60s | `mcp-shared/timeouts.MCP_CALL_TIMEOUT_S`（`server.py:39`） | 既有，不改 |
| 锁等待 | 5s | `SET SESSION innodb_lock_wait_timeout = 5` | 事务开始前设置，避免默认 50s 吃掉全部预算 |
| 单条只读语句 | 30s | `SET SESSION max_execution_time = 30000` | **MySQL 仅对只读语句生效**，只约束 `query` 步骤 |
| 单条写语句 | 无独立上限 | — | MySQL 无 DML 语句级超时；由 5s 行锁等待 + 60s 总超时共同约束 |

锁等待超时（1205）与死锁（1213）归 `lock_timeout`（`503`，可重试），且**已回滚**。

---

## 5. 并发语义与幂等（FR-014 / SC-006）

并发两种等价写法，均在事务内：

1. 守卫查询 `SELECT ... FOR UPDATE` + `expect_rows: 1` —— 当前读加行锁，锁住判断对象；
2. 带条件的写 `UPDATE ... WHERE qty >= :qty` + `expect_affected: 1` —— CAS，`rowcount` 即判断结果。

平台**不提供**额外锁服务/分布式锁。20 并发争抢同一守卫条件时，最多 1 个成功，
其余返回 `assert_failed`（`400`，`retryable=false`），不出现负库存类部分写入（SC-006）。

**幂等**：一期不提供平台级幂等键（plan 已按章程 VI 登记豁免）。等价保护由
「业务唯一约束 + `expect_affected`」表达——重复执行会命中 `conflict` / `assert_failed` 并整体回滚，
不产生第二次写入。调用方超时重试前应确认这一点；二期再评估幂等键。

---

## 6. 与既有工具契约的差异

| 维度 | `table` / `custom` | `script` |
|---|---|---|
| 执行器 | `sql_exec.execute` | `tx_exec.execute`（新增） |
| 共用原语 | `sql_common`（异常分类、参数绑定、NULL 剔除） | 同左，**不引用彼此私有符号** |
| 连接 | 一次调用一连接、`autocommit=True` | 一次调用一连接、`autocommit=False`、显式 `commit/rollback` |
| 语句数 | 1 条 | 1..20 条（按声明顺序） |
| 成功 `data` | `{result:[...]}` 或 `{affected_rows:n}` | `{steps:[...], result:[...]}` |
| 失败 `error` | `{code, message}` | 追加 `reason` / `step` / `rolled_back` / `retryable` |
