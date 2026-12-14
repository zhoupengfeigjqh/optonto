---
description: "Task list for 016-transactional-interface"
---

# Tasks: 数据库接口 · 事务接口（`mode: script`）

**Input**: Design documents from `/specs/016-transactional-interface/`

**Prerequisites**: `plan.md`、`spec.md`、`research.md`、`data-model.md`、`contracts/`（rest-api / interfaces-yaml / tool-contract）、`quickstart.md`

**Tests**: 按章程 III 强制覆盖（非可选）。core 用 `unittest`（`tests/` 平行树，偏差已在 plan「偏差登记」豁免）；
business-mcp 用 `pytest`（`business-mcp/tests/`）；frontend 用 `Vitest + jsdom`（与源文件同目录 `<模块>.test.ts(x)`）。

**Organization**: 按用户故事分组；编号严格递增；`[P]` = 不同文件、无依赖，可并行。

## Path Conventions

多服务仓库：`core-backend/`、`business-mcp/`、`frontend/src/`、`mcp-shared/`、`mysql/`。

---

## Phase 1: 契约与文档（已完成）

- [x] **T001** `contracts/rest-api.md`：script 请求/响应、`_assemble` 分流与去重键、创建期 400 文案（含「允许自定义 SQL」未开启）+ 1 条 409 冲突、`regenerate` 拒绝、§7 列表/汇总扩展（`mode`/`steps`/`by_mode`）、§8 前端类型
- [x] **T002** [P] `contracts/interfaces-yaml.md`：`sql` 字段约束、`decls` 校验点、共用原语（`sql_common`）契约、执行伪代码、输出与失败语义
- [x] **T003** [P] `contracts/tool-contract.md`：`tools/list` 的 `outputSchema`、成功/失败信封（`reason`/`step`/`rolled_back`/`retryable`）、`isError` 边界、超时分层、并发与幂等口径
- [x] **T004** [P] `quickstart.md`：A 创建 / B 成功 / C 第 3 步失败零残留 / D 守卫 / E 20 并发 / F 创建期拒绝 / G 开关与三模式共存 / H 删除 / **20 组失败场景矩阵**
- [x] **T005** `data-model.md` 与规格对齐：错误口径（`code` + `reason`）、`expect_affected`/`expect_rows` 均必填、`mode`/`steps`/`by_mode` 出口、`tables` 白名单口径、`connection_lost` 与「提交结果不确定」

---

## Phase 2: Foundational（阻塞所有故事）

**Purpose**：声明能被校验、加载、分发，列表/汇总/卡片能正确区分三种模式；未完成前任何故事都无法端到端验证。

### 后端：共用原语与校验

- [x] **T006** `business-mcp/sql_common.py`（新增）：`Reject`、`ARGUMENT_ERRNOS`/`RETRYABLE_ERRNOS`、`classify_error(exc)`、`bind_named_params(statement, arguments, optional)`、`strip_nulls`、`short_error`、`strip_trailing_semicolon`。纯函数、无 HTTP、无业务语义
- [x] **T007** `business-mcp/sql_exec.py`：删除本地私有副本，改为从 `sql_common` 导入（内部调用点同步改名）；**行为与返回形状逐字不变**
- [x] **T008** [P] `business-mcp/tests/test_sql_common.py`（新增）：errno 分类 5 类、`bind` 缺值 `Reject`、同名参数多次绑定、字符串内 `:name` 不绑定、`strip_nulls` 递归
- [x] **T009** `core-backend/services/sql_guard.py`：新增 `validate_script_step(statement, op, tables) -> dict`（sqlglot 节点类型 + 首关键字双重判定；禁 DDL/`REPLACE`/多语句/`_FORBIDDEN_FUNCS`/`LOAD DATA`；返回 `{ok, statement, tables, params, warnings}`）。**既有 `validate/bind/check_declared` 一字不改**
- [x] **T010** [P] `core-backend/tests/test_sql_guard.py`：补 8 组 script 用例（四类 op 正常、DDL、`REPLACE`、多语句、类型与 op 不符、越界表、字符串内伪参数、超长）
- [x] **T011** `core-backend/services/transaction_script.py`（新增）：`validate_script_op(item)`（步骤数/写步骤/`expect_*` 必填/output_step/output_columns/参数单向校验）、`script_output_schema(columns)`、`script_description(connection, tables, steps)`、`build_script_tool(conn, item) -> (tool, warnings)`（先校验 `conn.allow_custom_sql`，未开启即 400；`warnings` 含「事务会执行写操作，请使用具备必要权限的账号」）
- [x] **T012** [P] `core-backend/tests/test_transaction_script.py`（新增）：`sql` 节键名、`outputSchema`（写步骤缺省/查询步骤手工两种）、命名与标题缺省、创建期 400 文案逐条命中（含「未开启允许自定义 SQL」；步骤类文案含「第 N 步」）
- [x] **T013** `core-backend/services/database_interfaces.py`：新增 `_is_script_op`；`_needs_table_schema` 排除 script（L222-228）；`_assemble`（L172-208）去重键改 `(mode, op)`、script 至多一项、新增 script 分支；`regenerate_interface`（L409）对 script 抛 `InvalidInputError`
- [x] **T014** [P] `core-backend/tests/test_database_interfaces.py`：分流 7 例（表+custom+script 混批、同 `op` 不同 `mode` 不算重复、两个 script 条目 400、script 不触发「请先选择数据表」、script 不读表结构、`allow_custom_sql=false` 时 400、regenerate 拒绝）
- [x] **T015** `core-backend/services/database_interfaces.py` `_project`（L292-321）：追加 `mode`（恒返回三值）与 `steps`（仅 script）；`output_count` 对 script 只数 `result.items.properties`
- [x] **T016** `core-backend/services/database_interfaces.py` `summary_interfaces`（L342）：追加 `by_mode {table,custom,script}`；`by_op` **只统计 `table` 模式**
- [x] **T017** [P] `core-backend/tests/test_database_interfaces_api.py`：`fastapi.testclient` 覆盖
  ① script preview/create 的正常 200、400（创建期文案）、409（同名未 overwrite）、404（连接不存在）；
  ② 列表投影（script 带 `mode`+`steps`，table/custom 带 `mode` 不带 `steps`，`output_count` 口径）；
  ③ summary（`by_mode` 正确、事务不计入 `by_op`、`total` 恒等）
- [x] **T018** `business-mcp/decls.py`：`SQL_MODES` 加 `"script"`；`_validate_sql` 在 mode 判定后分流 `_validate_script_sql(sql, op)`；校验 `contracts/interfaces-yaml.md` §4 全部条目（含 `expect_*` 必填、禁止混入表模式/custom 专有键）
- [x] **T019** [P] `business-mcp/tests/test_decls.py`：7 例（合法、空 steps、无写步骤、21 步、缺 `expect_affected`、守卫缺 `expect_rows`、混入表模式键）
- [ ] **T020** `business-mcp/server.py`：`_call_sql` 增加 `sql.mode == "script"` 分流到 `tx_exec.execute`；其余模式仍走 `sql_exec.execute`
- [ ] **T021** [P] `business-mcp/tests/test_server.py`：3 例（script 走 `tx_exec`、table/custom 走 `sql_exec`、未知工具仍报错）

### 前端：类型与卡片口径

- [x] **T022** `frontend/src/api/database-connections.ts`：`OpMode` 三值、`ScriptStepInput`、`OpInput` 扩展 `steps/output_step`、`DatabaseInterface` 增 `mode`/`steps?`、`InterfaceSummaryItem` 增 `by_mode`（不加未消费字段）
- [x] **T023** `frontend/src/components/Design/database-config/cards.tsx`：按 `by_mode` 追加「事务 s」展示；表/自定义计数仍取 `by_op`
- [x] **T024** [P] `cards.test.tsx`：有/无事务接口两种文案、`total` 与 `by_mode` 不等时不炸、旧 summary（无 `by_mode`）降级不显示事务段

**Checkpoint**：`interfaces.yaml` 能写入并加载 script 声明，`/tools` 可见且 `outputSchema` 正确，
列表/汇总/卡片能区分三种模式；调用尚未真正执行事务。

---

## Phase 3: User Story 1 - 多步写操作一次提交（P1）🎯 MVP

**Goal**：两步事务全部成功 → 一次 `commit` → 返回 `steps` 摘要与输出步骤结果。
**Independent Test**：两步事务成功调用，库存与单据状态同时变化，`data.steps` 长度 2。

- [x] **T025** `business-mcp/tx_exec.py`（新增）成功路径：`resolve_connection` → 开事务前完成全部语句绑定 → `connect(autocommit=False)` → `SET SESSION innodb_lock_wait_timeout=5`、`SET SESSION max_execution_time=30000` → 逐步 `execute` 并记录 `{index, op, affected_rows|rows, elapsed_ms}` → 取 `output_step` → `commit` → `ok({steps, result})`；`finally` 关闭游标与连接
- [x] **T026** [P] `business-mcp/tests/test_tx_exec.py`（新增）：成功用例（`commit` 一次、`rollback` 零次）、两条 `SET` 已发出、绑定失败发生在连接之前、`steps` 字段、`output_step` 指向写/查询两种 `result`、`output_columns` 缺省 `affected_rows`
- [x] **T027** `frontend/src/components/Design/database-config/TransactionScriptEditor.tsx`（新增，<300 行）：步骤表格（op/语句/期望行数/增删/上下移）、参数声明、输出步骤与输出列、写操作风险提示（FR-017）
- [x] **T028** [P] `TransactionScriptEditor.test.tsx`（新增）：渲染初始态、增删步骤、上下移边界、`expect_affected`/`expect_rows` 默认 1、输出列增删、风险提示存在、键盘可达（Tab）
- [x] **T029** `frontend/src/components/Design/database-config/transaction-script.ts`（新增）：`validateDraft`（前端预检，文案与后端同风格）、`buildScriptOp`（`{op:'query', mode:'script', tool_name, title, tables, sql_params, steps, output_step, output_columns}`）、默认值填充
- [x] **T030** [P] `transaction-script.test.ts`：预检 6 条（空步骤/无写步骤/21 步/缺 expected/查询步缺输出列/表重复）、`buildScriptOp` 形状与 `tables` 去重
- [x] **T031** `frontend/src/components/Design/database-config/interface-payload.ts`（新增，从弹窗抽出的纯函数）：`buildTablePayload` / `buildCustomPayload` / `buildScriptPayload`，三模式载荷互不污染
- [x] **T032** [P] `interface-payload.test.ts`：三种载荷形状、script 只含 script 键、table/custom 载荷与改造前逐字一致
- [x] **T033** `CreateInterfacesModal.tsx`：接入 script 分支（渲染条件受 `conn.allow_custom_sql`）、选中时隐藏表字段与 `SqlQueryEditor`、挂载 `TransactionScriptEditor`；本阶段入口先用内联 `Checkbox` 完成 MVP，Phase 4 再抽成受控组件（行为不变）
- [x] **T034** [P] `CreateInterfacesModal.test.tsx`：script 分支（切编辑器、预览/保存三态、`overwrite` 推导、`allow_custom_sql=false` 不渲染入口）

**Checkpoint**：MVP 可端到端跑通（quickstart 场景 A、B）。

---

## Phase 4: User Story 2 - 入口互斥、彼此隔离（P1）

**Goal**：两个入口互斥且都不选时行为不变。
**Independent Test**：勾选 A 再勾 B，A 自动取消且草稿不残留；都不选仍按表模式创建。

- [x] **T035** `frontend/src/components/Design/database-config/InterfaceModeSelector.tsx`（新增，<120 行）：把 T033 的内联 `Checkbox` 抽出为受控组件（两个入口 + `aria-label` + 互斥回调），行为不变
- [x] **T036** [P] `InterfaceModeSelector.test.tsx`：双向互斥、回调不重复触发、`allow_custom_sql=false` 时整体不渲染、键盘可操作
- [x] **T037** `CreateInterfacesModal.tsx`：接入 `InterfaceModeSelector`；切换时清空另一模式草稿；三态沿用既有 `loading`
- [x] **T038** [P] `CreateInterfacesModal.test.tsx`：互斥双向、草稿清空、都不选时 `payload.ops` 与改造前逐字一致
- [x] **T039** 回归：table / custom 分支的既有用例全部通过（SC-004）；`CreateInterfacesModal` 抽出后行数 ≤500

---

## Phase 5: User Story 3 - 条件不满足则一步都不执行（P2）

**Goal**：`expect_affected` / `expect_rows` 不符 → `assert_failed`，已回滚，后续步骤不执行。
**Independent Test**：守卫返回 0 行时，第 2 步的 `elapsed_ms` 不存在，库内零变化。

- [x] **T040** `tx_exec.py`：每步执行后比对期望（写步骤 `rowcount` vs `expect_affected`；查询步骤 `len(rows)` vs `expect_rows`），不符抛内部 `ScriptAbort(reason='assert_failed', step=i)`，**立即停止并 `rollback`**
- [x] **T041** [P] `test_tx_exec.py`：断言用例（第 1/2/3 步分别失败）、`expect_affected: 0`、`expect_rows: 0`（必须不存在）、失败后 `rollback` 恰好一次且无 `commit`
- [x] **T042** `tx_exec` 模块 docstring：写明并发两种等价写法（`FOR UPDATE` + `expect_rows`；条件写 + `expect_affected`），**不新增锁服务**
- [x] **T043** [P] `test_tx_exec.py`：并发语义（两连接假游标模拟 rowcount 0/1，断言最多一个成功路径）

---

## Phase 6: User Story 4 - 失败能定位到具体步骤（P2）

**Goal**：失败必有 `step` / `reason` / `rolled_back` / `retryable`，且区分「条件不满足」与「系统故障」。
**Independent Test**：唯一键冲突返回 `409 conflict` + `step`；守卫断言返回 `400 assert_failed`；均 `rolled_back=true`。

- [x] **T044** `tx_exec.py`：错误归类（`sql_common.classify_error` → `reason` 映射；新增 `connection_lost`；提交阶段断连返回 `upstream_error` 且省略 `rolled_back`，文案含「结果不确定」）
- [x] **T045** [P] `test_tx_exec.py`：六类 `reason` 各一例 + `commit` 失败 + 提交阶段断连
- [x] **T046** `tx_exec.py`：参数校验语义（必填/类型/语句引用未声明参数 → `param_invalid`，`rolled_back:false`，**零语句执行**）
- [x] **T047** [P] `test_tx_exec.py`：边界——连接名不存在、事务开始前不可达 → 抛 `RuntimeError`（MCP `isError`）；开始后任何异常 → 信封
- [x] **T048** `frontend/src/components/Design/data-engine/ConnectTestModal.tsx`：失败时在 `error.message` 之下追加「第 N 步 / 已回滚 / 可重试（`reason`/`rolled_back`/`retryable`）」
- [x] **T049** [P] `ConnectTestModal.test.tsx`：事务失败信封渲染、普通失败（无扩展字段）不回归、结果不确定提示

---

## Phase 7: User Story 5 - 维护不影响其他接口（P3）

**Goal**：列表/详情可读步骤；删除/覆盖保存不影响表模式与 custom 接口。
**Independent Test**：同连接三类接口共存，删除事务接口后另两类调用结果不变。

- [x] **T050** `InterfacesModal.tsx` + `interface-schema-view.ts`：按 `mode` 分支，script 展示步骤表（op/语句/期望行数）与输出步骤（纯派生函数）
- [x] **T051** [P] `InterfacesModal.test.tsx` / `interface-schema-view.test.ts`：步骤表渲染、table/custom 详情不回归
- [x] **T052** `core-backend/tests/test_database_interfaces_api.py`：删除事务接口后 `total`/`by_mode` 与其余条目不变；落盘失败 → 500 且旧文件完好（`fs_store` 打桩）
- [x] **T053** [P] `core-backend/tests/test_database_interfaces.py`：旧文件（无 `mode: script`）读取不产生迁移写入

---

## Phase 8: 收尾与验收

- [x] **T054** core：`python -m unittest discover -s tests` 全绿；新增/修改文件均 ≤500 行
- [ ] **T055** [P] business-mcp：`pytest` 全绿，含容器内真 MySQL 的 `test_tx_exec` 集成用例与 quickstart 的 20 组失败矩阵（#1–#20）
- [x] **T056** [P] frontend：`npm run test` 全绿、`npm run build` 通过；`vitest.config.ts` 覆盖率 include 登记 `transaction-script.ts`、`interface-payload.ts`、`InterfaceModeSelector.tsx`、`TransactionScriptEditor.tsx`（阈值 80）
- [ ] **T057** 按 `quickstart.md` 逐场景手工验收（A–H + 20 组矩阵 + 故障演练），记录 SC-001/SC-005/SC-006 实测值
- [ ] **T058** 契约核对（章程 VI）：REST 字段、`interfaces.yaml` 键名、工具 `inputSchema`/`outputSchema` 三处逐字一致；`reason`/`step`/`rolled_back`/`retryable`/`steps`/`by_mode` 均有消费者
- [ ] **T059** 文档收尾：`specs/contracts/mcp-tools.md` §1.1 与 013 契约的 016 扩展注记已落盘；`plan.md` 结构与实际产物一致；`research.md` 14 条决策无未决项

---

## 依赖关系

```text
T006 → T007 → T008
T009 → T010
T011 → T012
T013 → T014
T015 → T016 → T017
T018 → T019
T020 → T021
T022 → T023 → T024（前端类型/卡片）
T025 → T026（US1 后端）
T022 → T027/T029/T031 → T028/T030/T032 → T033 → T034（US1 前端）
T035 → T036 → T037 → T038 → T039（US2）
T040 → T041；T042 → T043（US3）
T044 → T045；T046 → T047；T048 → T049（US4）
T050 → T051；T052/T053（US5）
全部 → T054..T059
```

**MVP 切分**：Phase 1–3 完成即具备「建两步事务、成功提交、前端可操作」的最小可用能力；
Phase 5–6 才具备「条件不满足零执行 + 失败可定位」的完整验收语义。
