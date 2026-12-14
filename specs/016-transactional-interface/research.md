# Phase 0 研究：数据库接口 · 自定义事务

**日期**：2026-12-13 | **输入**：[spec.md](./spec.md) | **计划**：[plan.md](./plan.md)

本文件固化「自定义事务」实施前的技术决策。所有结论均以仓库现有实现为基准，**不新增依赖、不新增容器**。

---

## D1. 事务实现方式：驱动原生显式事务

**Decision**：在 `business-mcp` 新增 `tx_exec.py`，用 `mysql-connector-python` 原生能力实现：`autocommit=False` → 执行步骤 → `commit()` / `rollback()`。

**Rationale**：

- `business-mcp` 是**全仓唯一持有业务库连接与凭据**的进程（`business-mcp/sql_exec.py:60-74` 从 `.data/database/connections.json` 读连接），事务必须与写在同一进程、同一连接内完成。
- 现有 `_connect()` 硬编码 `autocommit=True`（`business-mcp/sql_exec.py:77-87`），一次调用一条语句、用完即关（`:310-340`），无法承载多步。
- `mysql-connector-python` 已安装（`business-mcp/requirements.txt:7`），原生支持 `conn.autocommit = False`、`conn.commit()`、`conn.rollback()`，**不需要引入 SQLAlchemy 或任何事务管理器**。

**Alternatives considered**：

| 方案 | 否决原因 |
|---|---|
| SQLAlchemy `engine.begin()` | 新增重量级依赖，且现有代码直接用驱动；为一个功能引入 ORM 与项目“不引入非必要第三方库”的治理条款冲突 |
| 存储过程 / `START TRANSACTION` 多语句 | 需要放开多语句与 DDL，触碰 `sql_guard` 的单条安全边界（`core-backend/services/sql_guard.py:180-182`） |
| 在 `data-engine-executor` 编排多次 MCP 调用 | 每次 `callTool` 新建会话（`data-engine-executor/executor.py:42-62`），下游各自提交，只能做 saga，做不到“整体不生效” |

---

## D2. 声明形态：新增 `mode: script`，与 `table` / `custom` 并列

**Decision**：落盘声明为 `sql.mode = "script"`，并新增 `sql.steps[]`、`sql.output_step`；沿用现有 `sql.params` 与 `inputSchema`。

**Rationale**：

- 现有分派点是 `core-backend/services/database_interfaces.py:172-208` `_assemble()`，按 `op.mode` 分出 `custom` 与表模式；新增分支不会改动两条既有路径。
- `business-mcp/decls.py:86-115` 的 `_validate_sql()` 同样按 `mode` 分流，新增 `script` 分支即可，`custom` 校验逻辑完全不动。
- 一步一声明（而非拼接成一个字符串）才能做到“每步单条 + 可断言 + 可定位失败步骤”。

**Alternatives considered**：

- 复用 `mode: custom` 增加 `steps` 字段：会污染只读查询语义，且运行期 `SELECT * FROM (<statement>) LIMIT 500` 的包装（`business-mcp/sql_exec.py:218`）对多步不成立。
- 新建独立的 `transaction_interfaces.yaml`：多一份存储与一套读写/重启逻辑，与“轻量化”冲突；现有 `interfaces.yaml` 已是接口声明的唯一落点。

---

## D3. 并发守卫：`FOR UPDATE` 或 CAS，靠期望行数兜底

**Decision**：条件判断允许两种等价表达：

1. 守卫查询 `SELECT ... FOR UPDATE` + `expect_rows`；
2. 带条件的写 `UPDATE ... WHERE <业务条件>` + `expect_affected`。

两者都在同一事务内，任何不符即抛断言失败并回滚。

**Rationale**：

- MySQL 默认 REPEATABLE READ，普通 `SELECT` 是快照读，判断后条件可能被并发修改；`FOR UPDATE` 是当前读并加行锁，能在事务内“锁住”判断对象。
- 更简单的写法是 CAS：`UPDATE ... WHERE qty >= :qty` 的 `affected_rows` 天然反映条件是否成立，不需要额外 SELECT。
- 二者都由步骤自身的 `expect` 兜底，无需平台级锁服务或分布式锁。

**Alternatives considered**：

- 平台加“条件表达式 DSL”：需要一个表达式解析器与执行器，重量级，且无法覆盖任意业务条件。
- 依赖 agent 侧规则闸做前置判断：闸在 agent-backend，跨进程、发生在调用前，**无法参与事务**，条件与写之间仍有竞态。

---

## D4. 断言机制：`expect_rows` / `expect_affected`

**Decision**：`expect_affected`（写步骤）与 `expect_rows`（守卫查询）**都必填**，不做隐式缺省；前端表单默认填 1，提交时始终带上。

**为什么不给 `expect_rows` 默认 1**：缺省会让「多行守卫」被默认值误判为失败，也会让「漏填」变成「看似有断言、实则恒为 1」的静默错误。必填 + 前端默认值既保留易用性，又保证声明即契约；`expect_rows: 0` 表达「必须不存在」。

**Rationale**：

- 业务上“影响 0 行”往往不是错误而是“条件不满足”，必须与 SQL 异常区分。
- 默认值 1 覆盖绝大多数场景，减少配置负担；显式声明 0 支持“唯一性前置校验”（如“不存在才插入”）。
- 断言失败返回 400 且带步骤序号，前端可直接展示（区别于 500 的数据库错误）。

**Alternatives considered**：

- 不设断言，只靠 SQL 异常：并发下“更新 0 行”会被误判为成功，直接违背“条件不满足则不执行”。
- 用 `RAISE`/自定义函数：需放开存储过程，与 D3 的安全边界冲突。

---

## D5. 参数模型：统一入参，步骤间不传值

**Decision**：接口级声明一份 `params`，所有步骤共用；不允许“上一步结果作为下一步输入”。

**Rationale**：

- 与现有接口契约一致：一个工具一个 `inputSchema`（`core-backend/services/interface_schema.py:491-507`），调用方只传一份参数。
- 创建期可**完全静态校验**：扫描每个 `statement` 的命名参数，必须都在 `params` 中声明，避免运行期才报“参数缺失”。
- 无需表达式引擎、结果映射语法，声明结构与前端表单都保持最简（op / 语句 / 期望行数）。

**Alternatives considered**：

- 步骤级输入映射（`from_step: 1.result[0].id`）：需要结果选择器与类型推导，前端表单复杂度翻倍；本期业务场景（扣库存 + 写流水 + 改状态）共享入参即可。
- 用 `LAST_INSERT_ID()` 串联：属于隐式耦合，且要求每步都感知前一步，违背“内部动作不依赖”的明确约束（FR-019）。

---

## D6. 错误分类与返回结构

**Decision**：

| 情形 | 通道 | 语义 |
|---|---|---|
| 断言失败（`expect_rows` / `expect_affected` 不符） | `400` + `step` + `assert_failed` | 业务条件不满足，已回滚 |
| 约束冲突（唯一键/外键，errno 1062/1452 等） | `409` + `step` | 业务冲突，已回滚 |
| 锁等待超时 / 死锁（1205/1213） | `503` + `step` + 可重试 | 已回滚 |
| 事务中途连接断开（errno 2006/2013 等） | `503` + `step` + `connection_lost` + 可重试 | 未提交事务由数据库隐式回滚，仍标注已回滚 |
| 其他 SQL 错误 / 语句超时 | `500` + `step` + `upstream_error` | 已回滚 |
| **提交阶段**连接断开 | `500` + `step` + `upstream_error`（不可重试） | **结果不确定**：不得声称成功或已回滚，提示核对数据 |
| 参数缺失/类型不符（执行前） | `400` + `param_invalid` | 一步未执行 |

**Rationale**：复用 `business-mcp/sql_exec.py:280-307` `_classify()` 的既有 errno 分类，只在外面包一层“步骤序号 + 是否回滚”；MCP 信封仍为 `{success,data,error}`，前端无需新协议。

**Alternatives considered**：把所有失败统一成 500 —— 会让“条件不满足”看起来像系统故障，与 FR-010/FR-018 冲突。

---

## D7. 超时分层

**Decision**：

- 总超时沿用 `mcp-shared/timeouts.MCP_CALL_TIMEOUT_S = 60s`（`business-mcp/server.py:39` 已用 `asyncio.wait_for` 包裹执行）；
- 事务开始前设置会话级 `innodb_lock_wait_timeout = 5`；
- 每条写语句设置 `max_execution_time = 30`；
- 任一超时 → 回滚 → 按 D6 分类返回（锁等待算可重试 503）。

**Rationale**：MySQL 默认 `innodb_lock_wait_timeout=50`，与 60s 总超时几乎重叠，不显式调小会“锁等待吃掉整个请求预算”，且无法区分“慢查询”与“等锁”。

**Alternatives considered**：只依赖总超时 —— 超时后连接被取消，无法保证 rollback 执行完，可能留下悬挂事务。

---

## D8. 输出选择与探测策略

**Decision**：`sql.output_step` 指定返回哪一步的结果（缺省=最后一步的写结果）；输出列**要求手工声明**，不复用 `LIMIT 0` 探测。

**Rationale**：现有探测（`core-backend/services/database_interfaces.py:97-119`）会把语句包成 `SELECT * FROM (<statement>) LIMIT 0` 并真实执行绑定——对写语句会误执行，必须禁用。

**Alternatives considered**：事务内探测后立即回滚 —— 需要在创建期连业务库并承担副作用风险，收益不抵复杂度。

---

## D9. 复用清单（不重复造）

| 能力 | 复用点 |
|---|---|
| SQL 静态校验（单条/白名单/只读判定） | `core-backend/services/sql_guard.py`（新增 `validate_script_step`，不改既有函数） |
| 入参 JSON Schema | `core-backend/services/interface_schema.py:491-507` `params_input_schema` |
| 声明原子落盘 | `fs_store` 临时文件 + `os.replace` |
| MCP 统一信封与错误分类 | `business-mcp/sql_exec.py` 的 `ok/fail/_classify` |
| 工具命名/标题/重启 | `core-backend/services/database_interfaces.py` 既有生成流程 |
| 前端弹窗与三态 | `CreateInterfacesModal.tsx` 既有加载/预览/保存模式 |

## D10. 执行原语单点收口：新增 `sql_common.py`，禁止跨模块用私有符号

**Decision**：把「异常分类 / 命名参数绑定 / NULL 剔除 / 短错误文案 / 业务拒绝异常」从 `sql_exec.py` 抽到
`business-mcp/sql_common.py`，`sql_exec.py` 与 `tx_exec.py` 各自 import 公开名（`Reject`、`classify_error`、
`bind_named_params`、`strip_nulls`、`short_error`）。

**Rationale**：章程 II 明确「模块间 MUST NOT 引用对方的下划线私有符号」；技术治理要求「跨服务/跨模块共用的
契约单点收口为一份实现」，副本必然漂移。`tx_exec` 若直接 import `sql_exec._classify` / `_bind_custom`，
既违章程又让两个执行器互相耦合。

**Alternatives considered**：在 `sql_exec.py` 里加 `classify_error = _classify` 别名——公开名与私有实现同处一模块，
`tx_exec` 仍依赖 `sql_exec` 这个「表/自定义执行器」，耦合方向不干净；抽公共模块更内聚。

---

## D11. 列表/汇总的数据出口：`mode` + `steps` + `by_mode`

**Decision**：
- 列表条目 `_project()` 增加 `mode`（恒返回 `table|custom|script`）与 `steps`（仅 script，含 op/statement/expect）；
- `GET /api/database-interfaces/summary` 增加 `by_mode: {table, custom, script}`，`by_op` **只统计 table 模式**。

**Rationale**：FR-016 要求详情展示步骤、FR-020 要求区分三种模式。既有投影只有 `op/tables/param_count`，
前端拿不到步骤，也没有模式标识——需求没有数据出口就无法实现。二者均为**新增可选字段**，013 的前端解析不受影响。

**Alternatives considered**：新增 `GET .../interfaces/{tool}` 详情端点——多一次请求与一份契约，收益不抵成本；
列表已按连接聚合，直接投影更轻。

---

## D12. 入口可见性：两个入口共享「允许自定义 SQL」开关

**Decision**：`allow_custom_sql` 语义明确为「允许手写 SQL（查询或写事务）」；关闭时「自定义 SQL 查询」与
「使用自定义事务」**都不渲染**，不新增第二个开关。

**Rationale**：事务接口能执行任意 INSERT/UPDATE/DELETE，若不受该开关约束，关闭自定义 SQL 后仍可建写接口，
连接级安全边界形同虚设。复用既有开关同时满足「不新增第二个开关」的假设。

---

## D13. 幂等：平台不做幂等键，靠业务约束兜底（章程 VI 显式豁免）

**Decision**：一期不提供幂等键；在 plan 的 Constitution Check 中显式登记豁免（理由、影响面、整改期限），
并在契约与界面提示「重复执行会被唯一约束/期望行数拦截」。**2026-12-13 维护者批准：先不做幂等。**

**Rationale**：章程 VI 要求「可重试的写操作 MUST 具备幂等语义」，而事务接口天然可重试。真实业务里唯一键 +
`expect_affected` 已能把重复执行转为 `conflict` / `assert_failed` 并整体回滚；平台级幂等键需要额外的调用方
契约（键生成、存储、过期），超出本期范围。显式豁免 + 兜底策略优于静默违反。

---

## D14. 测试目录：core 沿用 `tests/` 平行树属**登记的存量偏差**

**Decision**：`core-backend` 新增测试沿用 `tests/` 平行树，在 plan 的 Constitution Check 中登记偏差
（理由：core 现有 97+ 用例全在 `tests/`，无 co-located 基建；影响面：测试与被测文件不同目录；整改计划：
独立 spec 迁移并配置 discover）。

**Rationale**：章程「测试组织与命名」要求 co-located 且 MUST NOT 平行树。存量 013 已按同口径声明过，本次
不再重复发明口径，而是把偏差写进 plan（章程要求「不一致 MUST 显式记录并获得批准」），避免「只在 tasks 里
一句带过」。**2026-12-13 维护者批准：本次沿用 `tests/`，迁移由独立 spec 承担。**

---

## 未决项（进入任务阶段前确认）

- **无**。spec 的三项用户决策与 FR-019 已明确，本文件 14 条决策均在既有代码上可落地，无 NEEDS CLARIFICATION。
