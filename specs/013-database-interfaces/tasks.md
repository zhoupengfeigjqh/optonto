---
description: "Task list for 013-database-interfaces"
---

# Tasks: 数据库接口（按表生成 MCP 工具）

**Input**: Design documents from `/specs/013-database-interfaces/`

**Prerequisites**: `plan.md`、`spec.md`、`research.md`、`data-model.md`、`contracts/`

**Tests**: 本特性按章程 III 强制覆盖，测试任务必须执行（非可选）。core 端点必须同时有 service 单测与
`fastapi.testclient` 端点集成测试；core 沿用 `tests/` 平行树（D14 存量偏差声明）。

**Organization**: 按用户故事分组，每个故事可独立实现与验证；编号严格按阶段递增。

## Format: `[ID] [P?] [Story] Description`

- **[P]**: 可并行（不同文件、无依赖）
- **[Story]**: 所属用户故事（US1 / US2 / US3 / US4 / US5 / US6）
- 所有任务给出精确文件路径

## Path Conventions

仓库为多服务结构：`core-backend/`、`business-mcp/`、`frontend/src/`、根级 `docker-compose.yml`。

---

## Phase 1: Setup（共享准备）

- [x] **T001** 更新 `specs/contracts/rest-api.md`：登记 9 个接口端点（list / preview / create / delete / summary / regenerate / validate-sql / probe-sql / generate-sql）+ restart 的路径/请求/响应/错误码
- [x] **T002** [P] 更新 `specs/contracts/mcp-tools.md`：business-mcp 声明改为 `sql` 分支，记录 `tools.yaml` 下线与空清单启动口径
- [x] **T003** [P] 更新 `specs/2026-09-06-mcp-runtime-architecture.md`：business-mcp 定位改为“数据库型业务系统适配器”，删除 REST 依赖描述
- [x] **T004** 落地 compose 挂载：business-mcp 增加 `- ./.data:/app/.data:ro` 与 `BUSINESS_CONFIG_DIR=/app/.data`（供 Phase 2 真实验收；删除 Java 服务与双轨收尾留到 T068）

---

## Phase 2: Foundational（阻塞所有故事）

**Purpose**：生成、落盘、重启、加载四条基础链路；未完成前任何故事都无法验证。

- [x] **T005** 新增 `core-backend/services/database_interfaces.py`：常量与文件读写（`INTERFACES_FILE`、`read_all`、`_write_all`，经 `fs_store`；缺失=空、损坏=报错；读取路径不得写文件，满足 FR-020）
- [x] **T006** [P] 新增 `core-backend/tests/test_database_interfaces.py` 骨架：文件缺失/空/损坏、空清单、原子写、**读取不产生写入（人工编辑保留）**
- [x] **T007** 实现类型映射 `_json_type(col)`（varchar/int/decimal/datetime/enum/tinyint(1)/json；见 data-model §3）
- [x] **T008** [P] 补充 `test_database_interfaces.py` 类型映射用例（每个类型一条，含 `enum('a','b')` 解析与 varchar `maxLength`）
- [x] **T009** 新增 `core-backend/services/mcp_lifecycle.py`：`restart(service_key)`（白名单校验 → restart → 轮询 `/health` 20s → 超时带日志尾部）
- [x] **T010** [P] 新增 `core-backend/tests/test_mcp_lifecycle.py`：容器不存在 404、启动失败 502、就绪超时 504（docker 打桩）
- [x] **T011** `core-backend/routers/mcp_ctl.py` 新增 `POST /{service}/restart`（调用 `mcp_lifecycle`，不自造状态码）；`tests/test_mcp_service_naming.py` 补路由断言
- [x] **T012** 重写 `business-mcp/decls.py`：单文件加载、`sql` 分支校验、允许空清单、重复名/缺字段/非法 op 报错
- [x] **T013** [P] 重写 `business-mcp/tests/test_decls.py`：合法四类声明、空文件、缺字段、非法 op、重复名
- [x] **T014** 改造 `business-mcp/server.py` 的加载路径：`BUSINESS_CONFIG_DIR/business_interfaces/interfaces.yaml`，`list_tools` 输出声明中的 schema（含信封包装）；**新增 `sql` 分支，同时保留 `endpoint`/REST 分支（双轨）**，REST 分支与 `httpx` 的删除留到 T068
- [x] **T015** 更新 `business-mcp/requirements.txt`（+`mysql-connector-python`，**暂保留 `httpx`**）、`Dockerfile` 保持 `COPY config`；**本阶段不删除 `config/tools.yaml`**（存量 8 条映射仍依赖旧工具），删除留到 T068
- [x] **T016** 新增 `core-backend/tests/test_database_interfaces_api.py`：`fastapi.testclient` 覆盖 list / preview / create / delete 的**正常、异常、边界**（400/404/409/500）
- [x] **T017** [P] 同文件补 restart 端点集成测试：正常 200、白名单外 404、容器不存在 404、就绪超时 504

**Checkpoint**：空文件可启动、`/tools` 可返回声明列表且**旧 REST 工具仍在**（双轨）；5 个端点被集成测试覆盖；尚未实现 SQL 执行。

---

## Phase 3: User Story 1 - 由表创建接口（Priority: P1）🎯 MVP

**Goal**：选表 + 选操作 + 选参数 → 生成 schema → 落盘 → 重启 → `/tools` 可见。

**Independent Test**：对 `purchase_record` 生成「查 + 增」，重启后 `/tools` 两个工具 schema 正确。

- [x] **T018** [P] [US1] `test_database_interfaces.py`：四类操作的 `build_tools` 输出（字段、required、limit/offset、写操作 required、`select` 为空时 `affected_rows`）
- [x] **T019** [P] [US1] `test_database_interfaces.py`：无主键禁改删、视图只查、缺列报错、操作重复报错
- [x] **T020** [US1] 实现 `build_tools(connection, table, ops)`：命名（含 `tool_name` 显式覆盖）、标题、描述、四类 `sql` 定义、`input/outputSchema`（见 data-model §2）
- [x] **T021** [US1] 实现 `preview_interfaces()` 与 `create_interfaces()`：冲突检测、`overwrite` 语义、`created/updated/total` 返回
- [x] **T022** [US1] `core-backend/routers/database_connections.py` 新增 GET / POST preview / POST / DELETE 四个端点（只转发，异常走 `errors.DomainError`）
- [x] **T023** [US1] 生成/删除后调用 `mcp_lifecycle.restart("business")`，结果放入响应 `restart`；重启失败不回滚文件
- [x] **T024** [P] [US1] `frontend/src/api/database-connections.ts`：`DatabaseInterface` / `InterfaceOpInput` / `InterfacePreview` / `InterfaceRestart` / `InterfaceSummaryItem` 类型与 9 个请求函数（字段与契约逐字一致）
- [x] **T025** [US1] 新增 `frontend/src/components/Design/database-config/CreateInterfacesModal.tsx`：选表/选操作/逐操作选列/预览/提交（无主键禁改删、视图只查、写操作二次确认、错误三态）
- [x] **T026** [P] [US1] 新增 `CreateInterfacesModal.test.tsx`：操作联动、预览内容、提交载荷、提交失败提示
- [x] **T027** [US1] `DatabaseConfig.tsx` 接入创建入口与提交结果提示（含重启失败展示）

**Checkpoint**：US1 可独立验收（页面创建 → 工具可见）。

---

## Phase 4: User Story 2 - 查看与管理接口（Priority: P1）

**Goal**：卡片计数（一次汇总请求）+ 管理弹窗（列表/详情/删除/重新生成入口）。

**Independent Test**：创建 4 个接口后计数正确；弹窗详情与文件一致；删除后计数与 `/tools` 同步。

- [x] **T028** [P] [US2] `test_database_interfaces.py`：列表投影字段（含 `table_missing`）、删除、连接改名级联、连接删除级联
- [x] **T029** [US2] 实现 `list_interfaces()`（投影含 `table_missing`）、`delete_interface()`、`rename_connection()`、`delete_by_connection()`
- [x] **T030** [US2] 实现 `summary_interfaces()` 与 `GET /api/database-interfaces/summary`（独立前缀，避免 `/{name}` 冲突），补端点集成测试（空清单/多连接/文件损坏）
- [x] **T031** [US2] 连接改名/删除路由接线：`routers/database_connections.py` 的 update/delete 调用级联（删除确认文案含接口数量）；同批更新 `specs/012-database-config/contracts/rest-api.md` 中 DELETE 连接的级联语义
- [x] **T032** [P] [US2] `frontend/src/components/Design/database-config/cards.tsx`：卡片展示接口计数（查/增/改/删）与「查看接口」按钮
- [x] **T033** [US2] 新增 `InterfacesModal.tsx`：左列表（搜索/操作徽标）+ 右详情（sql/schema/生成时间/`table_missing` 标注）+ 删除确认 + 重新生成入口 + 空态/加载/失败重试
- [x] **T034** [P] [US2] 新增 `InterfacesModal.test.tsx`：空态、加载失败重试、详情渲染、删除确认、`table_missing` 标注、只读不重启（断言未调用创建/删除 API）
- [x] **T035** [US2] `DatabaseConfig.tsx` 用 summary 一次拉取计数，创建/删除/重新生成后刷新；summary 失败降级为不显示计数（不阻塞页面）

**Checkpoint**：US1 + US2 均可独立工作。

---

## Phase 5: User Story 3 - 映射与运行期打通（Priority: P1）

**Goal**：business-mcp 四类 SQL 执行 + 错误三分 + 映射页零改动可用。

**Independent Test**：真实调用四类工具，返回结构符合契约；映射页连接测试与输入/输出映射正常。

- [x] **T036** [P] [US3] 新增 `business-mcp/tests/test_sql_exec.py`：四类拼装、参数化（值不进 SQL 文本）、空 SET 拒绝、无 WHERE 拒绝、limit 上限 500、截断日志
- [x] **T037** [P] [US3] `test_sql_exec.py`：错误映射（超时/不可达 → RuntimeError；IntegrityError → `success=false`；NULL 递归剔除）
- [x] **T038** [US3] `business-mcp/server.py` 实现 SQL 执行：连接解析、四类语句、回读（`lastrowid` 或传入主键）、`ok/fail` 返回
- [x] **T039** [US3] 连接解析与失败文案：连接不存在、认证失败、库不存在、超时分别可读
- [ ] **T040** [US3] 按 `quickstart.md` 场景 D 走查：目标接口设置 → 连接测试 → 输入/输出映射 → 保存
- [x] **T041** [US3] 按 `quickstart.md` 场景 E 走查：四类真实调用 + 失败场景（缺参/唯一键冲突/数据库停机）
  —— 2026-12-06 实测：四类调用全通、缺参 400、唯一键冲突 409；**数据库停机**未实测（与「不可达 → isError」同一分支，已有打桩覆盖）

**Checkpoint**：接口可被映射与执行，MVP 完整闭环。

---

## Phase 6: User Story 4 - 表结构变更与维护（Priority: P2）

**Goal**：重新生成、缺失列报错、表不存在标注。

- [x] **T042** [P] [US4] `test_database_interfaces.py`：重新生成覆盖同名（保留 `name`/`title`/`created_at`）、缺列报错、表不存在
- [x] **T043** [US4] 实现 `regenerate_interface()` 与 `POST .../interfaces/{tool}/regenerate`（复用 `build_tools`），补端点集成测试
- [x] **T044** [US4] `InterfacesModal.tsx` 接入重新生成（预览确认 → 提交），详情展示生成时间与 `table_missing`
- [x] **T045** [P] [US4] `InterfacesModal.test.tsx`：重新生成预览、缺列错误提示、表不存在标注
- [x] **T046** [US4] 列表投影 `table_missing` 实现（读取 `information_schema` 判定，缺失表不影响列表返回）

**Checkpoint**：表结构变更可维护，不产生静默错位。

---

## Phase 7: User Story 5 - 自定义 SQL 查询（Priority: P2）

**Goal**：查询支持 `custom` 模式：选表白名单 + 手写 SQL + `:name` 参数 + 零行探测输出列 + 三道安全闸。

**Independent Test**：写一条 JOIN 聚合 SQL（带 `:startDate`），生成接口后调用返回聚合行；
把 SQL 改成 `DELETE`、引用未勾选表、多语句、`':startDate'`，保存全部被拒。

- [x] **T047** [P] [US5] 新增 `core-backend/tests/test_sql_guard.py` 恶意用例集：多语句、DML/DDL、`INTO OUTFILE`、`LOAD_FILE`、`LOAD DATA`、`SLEEP/BENCHMARK`、注释绕过、白名单外表、超长语句；每条断言“被拒绝”**且**目标表结构与行数未变
- [x] **T048** [P] [US5] `test_sql_guard.py` 参数用例：`:name` 提取、同名重复出现、字符串常量内伪参数、CTE/UNION
- [x] **T049** [US5] 新增 `core-backend/services/sql_guard.py`：sqlglot（`>=25,<26`）解析（MySQL 方言）、语句类型判定、表提取与白名单、参数提取、长度与只读检查；`requirements.txt` 增加 `sqlglot` 并锁定小版本，镜像重建并冒烟
- [x] **T050** [US5] 扩展连接模型与 UI：`allow_custom_sql`（默认关闭），连接编辑弹窗增加开关并提示“建议只读账号”；同批同步 `specs/012-database-config/contracts/rest-api.md` 与连接 schema
- [x] **T051** [US5] `database_interfaces.py` 增 `custom` 分支：`inputSchema` 由 `params` 生成（未声明类型拒绝保存）、工具名默认 `query_custom`（可改、全局唯一）、落盘结构校验
- [x] **T052** [US5] 实现输出探测 `probe_sql`：`SELECT * FROM (<SQL>) AS _probe LIMIT 0`，`cursor.description` 经 `_json_type_from_code` 映射（见 data-model §3.1），超时 10s；必填参数缺 `sample_values` 时 400
- [x] **T053** [US5] 支持手工声明 `output_columns`（名称 + 类型）：跳过探测直接生成 `outputSchema`；与探测结果同时存在时以手工为准并返回 `warnings`
- [x] **T054** [US5] 新增端点 `POST .../sql/validate`、`POST .../sql/probe` + 端点集成测试（400/504 覆盖）
- [x] **T055** [US5] `business-mcp/decls.py` 支持 `mode: custom`（启动校验 tables/statement/params/输出列）；`server.py` 执行：`:name` → `%s` 保序（同名重复绑定）、外层 `LIMIT 500`、超时 60s
- [x] **T056** [P] [US5] 新增 `business-mcp/tests/test_custom_sql.py`：绑定顺序、重复参数、LIMIT 包裹、错误三分
- [x] **T057** [US5] 新增 `frontend/src/components/Design/database-config/SqlQueryEditor.tsx`：模式切换、SQL 文本框、参数表（含示例值）、校验/探测按钮、手工声明列、双栏预览
- [x] **T058** [P] [US5] 新增 `SqlQueryEditor.test.tsx`：校验失败展示、缺示例值提示、探测结果、手工声明、参数必填校验、保存载荷（`mode/tables/statement/sql_params/output_columns`）
- [x] **T059** [US5] 按 `quickstart.md` 场景 H 走查（含 5 个反例）
  —— 2026-12-06 实测：1 个 JOIN/聚合正例通过；5 个反例（多语句 / DML / 越界表 / 字符串内伪参数 / `INTO OUTFILE`）全部拒绝，拒绝率 100%

## Phase 8: User Story 6 - 自然语言生成 SQL（Priority: P3）

**Goal**：NL→SQL，所选表 schema 作为 system prompt；生成结果必须过与手写相同的校验；不自动保存。

**Independent Test**：输入“按原材料汇总本月采购量”生成单条 SELECT，只用选中表、参数为 `:name`；
手工改成含 `DROP` 后保存被拒；未配置模型时明确报错。

- [x] **T060** [US6] 新增 `core-backend/prompts/sql_generate.py`（system prompt：schema + 单条 SELECT + 只用给定表 + `:name` + 只输出 SQL）
- [x] **T061** [US6] 新增 `core-backend/services/sql_generate.py`：复用 `llm_utils`，温度 ≤0.2、超时 30s、无 Key 报 503、校验失败回喂一次
- [x] **T062** [US6] 新增端点 `POST .../sql/generate` + 集成测试（打桩 LLM：成功 / 未配置 / 超时 / 校验失败回喂）
- [x] **T063** [US6] `SqlQueryEditor.tsx` 接入「AI 生成」：描述输入、loading、失败提示、结果填入编辑器不保存
- [x] **T064** [P] [US6] `SqlQueryEditor.test.tsx`：生成成功、未配置模型、超时、生成结果未通过校验的提示
  —— 2026-12-10 复核对齐：补齐缺失的「504 超时透传且不覆盖编辑器」与「未通过校验时原文回填 + 原因常驻提示区」两例（此前仅有三例）
- [x] **T065** [US6] 按 `quickstart.md` 场景 I 走查
  —— 2026-12-06 实测：用 `config/.env` 的真实 Key 生成 1569ms，输出合规单条 SELECT（只用勾选表、`:name` 参数、`LIMIT 500`），零 warning

---

## Phase 9: Polish & 跨切面

- [x] **T066** ~~存量迁移（先建）~~ **取消（2026-12-06 策略变更）**：不按旧工具名迁移——接口由用户在前端
  「数据库配置 → 接口」自行设计（按表生成 / 自定义 SQL），`tools.yaml` 直接下线
- [x] **T067** ~~存量迁移（验证）~~ **取消（同上）**：旧 8 条映射不迁移；`data_engines.yaml` 的映射由用户按新接口重新配置
- [x] **T068** **下线与收尾**（已执行，不再以 T067 为前置）：
  - `business-mcp`：删除 `config/tools.yaml`、删除 `endpoint`/REST 分支与 `httpx` 依赖、去掉 `BUSINESS_API_BASE`、`Dockerfile` 去掉 `COPY config`；
  - `docker-compose.yml`：删除 `optonto-business-backend` 服务；
  - 删除 `business-backend/` 目录（git 已跟踪，可随时恢复）；
  - 确认 8080 不可达、`/tools` 只剩数据库接口。
- [x] **T069** [P] 清理 business-backend/8080 断言：核实 `test_service_topology_consistency.py` 无此断言；
  同批移除 `services/mcp_publish_registry.py` 的 `optonto-business-backend` 保留容器名
- [x] **T070** [P] `frontend/vitest.config.ts` 覆盖率 `include` 登记三个新组件（`SqlQueryEditor`、两个弹窗；`cards` 已登记，不重复添加）
- [x] **T071** 前端门禁：`cd frontend && npm run lint && npm run test:coverage`（0 error、四维 ≥80%）
- [x] **T072** core 门禁：`python -m unittest tests.test_database_interfaces tests.test_database_interfaces_api tests.test_sql_guard tests.test_mcp_lifecycle tests.test_mcp_service_naming` + coverage ≥80%
- [x] **T073** business-mcp 门禁：`pytest business-mcp/tests -v`
- [ ] **T074** 按 `quickstart.md` 场景 A–I 全量走查，测量并回写 SC-002（生成耗时）、SC-006（schema 一致性）、SC-009（自定义 SQL 耗时）、SC-010（安全拒绝率）到实测记录
- [ ] **T075** 清理存量 `target.headers` 与失效 `output_fields`（迁移辅助，见 spec Assumptions），记录遗留问题
  —— 随 T066/T067 取消而转为**用户重配映射时的 руками 清理**，不在本特性内批量改数据

---

## Dependencies & Execution Order

### Phase Dependencies

- **Setup（Phase 1）**：无依赖；T004 的挂载必须在 Phase 2 验收前完成；
- **Foundational（Phase 2）**：依赖 Setup，**阻塞所有用户故事**；
- **US1（Phase 3）**：依赖 Phase 2；是 MVP；
- **US2（Phase 4）**：依赖 Phase 2 的列表/删除能力；T030 与 US1 无冲突可并行；
- **US3（Phase 5）**：依赖 Phase 2 的加载链路；与 US1/US2 可并行（不同服务）；
- **US4（Phase 6）**：依赖 US1 的 `build_tools` 与 US2 的弹窗；
- **US5（Phase 7）**：依赖 US1 的创建链路与 Phase 2 的执行分支；可与 US2/US4 并行（不同文件为主）；
- **US6（Phase 8）**：依赖 US5 的校验管线与探测（生成结果复用同一套）；
- **Polish（Phase 9）**：T069–T070 可与 US4/US5 并行；**T066/T067 必须在 T068 之前**（先建后删、双轨收尾）；T069 依赖 T068。

### User Story Dependencies

- **US1**：无故事依赖（Phase 2 完成后即可开始）；
- **US2**：需要 US1 的声明结构作为列表投影输入；
- **US3**：不需要 US1/US2 完成即可先实现执行分支（用手工编写的 `interfaces.yaml` 验证）；
- **US4**：需要 US1 + US2；
- **US5**：需要 US1（创建链路）与 US3（执行分支验证）；
- **US6**：需要 US5（校验与探测）。

### Within Each User Story

- 测试先写并确认失败（T018/T019、T028、T036/T037、T042、T047/T048、T056）；
- service 先于 router；后端先于前端；
- 单个故事完成并验收后再进入下一个优先级。

### Parallel Opportunities

- T002/T003（文档）、T006/T008（测试骨架与类型用例）、T010（lifecycle 测试）可并行；
- US3 的 business-mcp 执行（T036–T039）与 US1 的 core 生成（T018–T023）可并行；
- US2 的前端（T032/T034）与后端（T028–T031）可并行，以契约为界；
- US5 的守卫测试（T047/T048）与 business-mcp 执行（T055/T056）可并行；
- T069/T070（拓扑清理与门禁登记）可与其他 Polish 任务并行。

---

## Parallel Example: User Story 1

```bash
# 并行：生成规则测试 + 前端 API 类型
Task: "T018 四类操作 build_tools 输出用例 in core-backend/tests/test_database_interfaces.py"
Task: "T024 前端类型与请求函数 in frontend/src/api/database-connections.ts"

# 并行：US3 执行分支测试（不依赖 US1 完成）
Task: "T036 四类 SQL 拼装用例 in business-mcp/tests/test_sql_exec.py"

# 并行：US5 守卫测试与执行测试（不同服务）
Task: "T047 SQL 守卫恶意用例集 in core-backend/tests/test_sql_guard.py"
Task: "T056 custom SQL 执行用例 in business-mcp/tests/test_custom_sql.py"
```

---

## Implementation Strategy

### MVP First（US1 + US3）

1. 完成 Setup + Foundational（含 T004 挂载、T016/T017 端点集成测试）；
2. 完成 US1（页面能生成接口）+ US3（能真实调用）；
3. **STOP & VALIDATE**：按 quickstart 场景 B/C/E 走查；
4. 此时已可替代 `tools.yaml` 的查询能力，可先迁移查询类映射。

### Incremental Delivery

1. Foundational → 空服务可启动、5 端点可测；
2. US1 → 页面生成接口（MVP）；
3. US3 → 映射与执行闭环；
4. US2 → 可查看/管理（交付完整）；
5. US4 → 表结构变更可维护；
6. US5 → 自定义 SQL（手写 + 探测 + 守卫）；
7. US6 → NL→SQL；
8. Polish → 先迁移（T066/T067）→ 再下线并移除双轨（T068）→ 门禁、清理。

### Parallel Team Strategy

1. 团队共同完成 Setup + Foundational；
2. 之后：A 做 US1（core 生成 + 创建弹窗）、B 做 US3（business-mcp 执行）、C 做 US2（查看管理）；
3. 最后合流做 US4、US5、US6 与 Polish。

---

## Notes

- [P] 任务必须落在不同文件，且不共享可变状态；
- 每个任务完成后可独立验证（单测、端点集成测试或 curl）；
- 禁止提交占位测试；外部依赖（docker、MySQL、LLM）必须打桩；
- 新增核心逻辑模块必须进覆盖率门禁 `include`；
- 测试组织沿用存量结构（D14），不在本特性内迁移；
- 强制顺序：**先建新接口并验证映射（T066/T067），再下线 Java 并移除双轨（T068）**，避免映射空窗；
- 双轨期（Phase 2 至 T068）：business-mcp 同时持有旧 REST 工具与新数据库接口，任一侧都可用。

---

## 执行记录（2026-12-06）

### 已完成（代码 + 门禁）

| 范围 | 交付 |
|---|---|
| 契约/架构 | T001（9 端点 + restart 路径登记在 `specs/012-database-config/contracts/rest-api.md`，权威版本为 `specs/013-database-interfaces/contracts/rest-api.md`）、T002（`mcp-tools.md` §1.1 sql 分支与空清单启动口径）、T003（运行面架构文档定位改为「数据库型业务系统适配器」）、T031/T050 同批更新 012 契约（改名/删除级联、`allow_custom_sql`） |
| core 生成 | `services/interface_schema.py`（类型映射 + 四类 schema）、`services/database_interfaces.py`（读/写/预览/创建/列表/汇总/删除/重新生成/级联/自定义 SQL）、`services/database_connections.py`（`allow_custom_sql`、`existing_tables`、`probe_columns`、改名与删除级联） |
| core 运行底座 | `services/mcp_lifecycle.py`（白名单 → restart → `/health` 20s → 超时带日志尾部）、`routers/mcp_ctl.py` 新增 `POST /{service}/restart`、`errors.py` 新增 `ResourceConflictError(409)` / `NotConfiguredError(503)` / `UpstreamTimeoutError(extra)` |
| core 自定义 SQL | `services/sql_guard.py`（sqlglot：单条 SELECT、表白名单、拒绝 DML/DDL/OUTFILE/LOAD DATA/SLEEP/可执行注释、`:name` 遮蔽解析与绑定）、`services/sql_generate.py` + `prompts/sql_generate.py`（温度 0.2、超时 30s、503/504、失败回喂一次） |
| business-mcp | `decls.py`（interfaces.yaml `sql` 分支 + 存量 `tools.yaml` 双轨）、`sql_exec.py`（四类拼装、参数化、`LIMIT 500`、错误三分、NULL 剔除）、`server.py`（`BUSINESS_CONFIG_DIR` 加载、`sql`/`endpoint` 双分支）、compose 只读挂载与 `BUSINESS_CONFIG_DIR` |
| 前端 | `api/database-connections.ts`（9 端点类型与函数）、`cards.tsx`（计数 + 接口入口）、`InterfacesModal`、`CreateInterfacesModal`、`SqlQueryEditor` + `sql-query.ts`、连接表单 `allow_custom_sql` 开关、`DatabaseConfig` 汇总一次拉取与刷新 |
| 门禁 | 前端 `eslint src` **0 error**（416 条存量 warning）；`vitest run` **572 passed / 47 files**；`vitest run --coverage` 四维 **97.9 / 89.7 / 90.6 / 97.9**（阈值 80，达标）；core 五文件 **169 passed**、新模块覆盖率 **86.88%**（阈值 80）；business-mcp `pytest` **48 passed** |

> 说明：`vitest run --coverage` 在覆盖率插桩下偶发 `[vitest-worker] Timeout calling "onTaskUpdate"` 的**运行器心跳超时**（非断言失败，572 条用例全绿、覆盖率报告正常生成）。同一轮不带 `--coverage` 的全量运行退出码为 0。

### 实现口径偏差（对 tasks 描述的微调，已按章程解释）

1. **类型映射落在 `services/interface_schema.py`，函数公开命名 `json_schema_of_column` / `json_schema_of_type_code`**
   （T007 写作 `_json_type`）：`database_interfaces.py` 需跨模块调用它，而章程 II 明令「跨模块不得引用下划线私有符号」，
   故改为公开名并把纯函数（类型映射 + schema 生成）独立成文件（单文件 ≤500 行）。
2. **`build_tools` 签名**：`build_tools(connection_name, table_schema, ops)`（T020 写作 `build_tools(connection, table, ops)`）——
   表结构由 `database_connections.get_table_schema` 取好后传入，避免生成逻辑与数据库访问耦合。
3. **同名冲突用 409**：新增 `errors.ResourceConflictError`（409），存量 `ConflictError` 保持 400 不动（避免影响既有端点契约）。
4. **`_json_type` 重命名同批更新了测试引用**：`tests/test_database_interfaces.py` 直接从 `interface_schema` 导入公开名。

### 增补（2026-12-07）入参必填方式 and / or

| 范围 | 交付 |
|---|---|
| 语义 | `query` 与 `mode: custom` 均支持：全必传（`require_all` → `inputSchema.required`）、至少传一个（`require_any` → `inputSchema.anyOf`，**只支持一组**）。`create`/`update`/`delete` 仍由表结构（非空列、主键）决定，不开放 |
| core | `interface_schema._require_groups`（表模式，`fields ⊆ where`）、`custom_require_any`（自定义，`fields ⊆ params[].name`、≥2、拒绝 `all`）、单字段 `any` 收敛为 `required`、工具描述写入中文口径 |
| core 回归 | `database_interfaces._op_input_from_sql` 回带 `require`——否则「重新生成」会静默抹掉配置（已加用例） |
| business-mcp | `decls._validate_require_groups` / `_validate_custom_sql` 启动期校验；`sql_exec._check_require_groups` 运行期硬拒（400）；自定义 SQL 未传的可选参数由「400」改为**绑定 NULL**（`(:a IS NULL OR col = :a)` 才可能成立） |
| 前端 | `CreateInterfacesModal` 查询必填方式下拉；`SqlQueryEditor` 参数声明支持 `# any: a, b` 指令；预览新增入参展示（必传/至少传一个着色 + 中文口径） |
| 文案 | 接口列表的「重新生成」改为「同步表结构」（仅界面文案，REST 路径 `POST .../interfaces/{tool}/regenerate` 与响应字段 `interface/restart` 不变）：原名易被读成「可编辑」，该端点实际只按库侧事实重算 schema，不动已选字段、标题与必填方式 |
| 门禁 | core `635 tests OK`（新增 14 例）、business-mcp `63 passed`（新增 7 例）、前端 `database-config` 目录 `135 passed / 10 files` |
| 未做 | 多组 OR（结构上 `anyGroups: string[][]` 已预留，UI/后端仅产一组） |

> 行为变更提示：自定义 SQL 里**未标 `required` 的参数缺省不再报错，而是绑定 NULL**（此前任何 `:name`
> 缺参都 400）。这是让 `required` 声明与运行期一致，也是「至少传一个」可成立的前提；
> 若某参数必须显式传入，请在声明行加 `:required`。

### 未完成（需要真实运行环境或前置验证，未勾选）

| 任务 | 阻塞原因 |
|---|---|
| T074 | `quickstart.md` 场景 A–I 全量走查尚未逐步跑完：D/E/H/I 的核心路径已在 2026-12-06 实测（见下节），A/B/C/F/G 未逐条走查；SC-006（schema 一致性）未做全表核对 |
| T075 | `target.headers` 与失效 `output_fields` 的清理需逐条核对存量 `data_engines.yaml`，随 T066/T067 取消转为用户重配映射时手工处理 |

> 已解除：T040/T041/T059/T065 在 2026-12-06 用真实 MySQL + 真实 LLM Key 完成核心路径实测（见下节），
> 剩余仅 T074 的逐步走查与指标回写；T066/T067 因策略变更取消，T068/T069 已执行完毕。

### 真实环境验证（2026-12-06）

**前置修复**：运行中的 `optonto-core-backend` / `optonto-business-mcp` 是旧镜像（无 013 代码，所有新端点 404），
已 `docker compose build` 后重建重启；重建后 9 个新路由与 `sql` 声明加载全部生效。

**走查抓到并修复的 4 个缺陷**（均已补单测）：

| 缺陷 | 现象 | 修复 |
|---|---|---|
| `create` 把有 DEFAULT 的列写成显式 `NULL` | 实调报 `1048 Column 'status' cannot be null`，默认值被覆盖 | `sql_exec.build` 只 INSERT 调用方实际提供的列 |
| `update` 要求传全部可改列 | 与 `inputSchema.required`（只要求主键）矛盾，部分更新被拒 | 只 SET 实际提供的列 |
| 参数缺失被归为可重试故障 | errno 1364/1048 落到兜底 `None`（MCP isError），违反 FR-017 | 新增 `ARGUMENT_ERRNOS` → 400 业务拒绝 |
| `sql/probe` 报 502 `Unread result found` | 只读 `description` 不消费结果集就关游标 | `mysql_client.probe_columns` 改用 `cursor(buffered=True)` |

**实测结果**：

| 项 | 结果 |
|---|---|
| 四类工具真调用 | `query` 返回数据；`create` 插入并回读（`status` 走默认「待入库」）；`update` 部分列 `affected_rows=1`；`delete` 1 行（重复删 0 行）；走查数据已清理 |
| 失败三分 | 唯一键冲突 → `success=false 409`；缺必填列 → `success=false 400`；不可达/超时保持 isError |
| 安全闸 | 5/5 全拒：多语句、DML、越界表、字符串内伪参数、`INTO OUTFILE` |
| 自定义 SQL | `probe` 404ms（`DECIMAL→string` 符合 data-model §3.1）；建接口 1823ms；聚合查询返回正确 |
| NL→SQL | 1569ms，生成合规单条 SELECT（`:startDate/:endDate` + `LIMIT 500`），零 warning |
| SC-002 生成+重启耗时 | 1799ms |
| SC-009 自定义 SQL 全链路 | probe 404ms / 建接口 1823ms |
| SC-010 安全拒绝率 | 5/5 = 100% |

**T068 下线结果**：`/tools` 仅剩 `interfaces.yaml` 的 5 条（`query`/`create`/`update`/`delete`/`query_purchase_summary`）；
`8080` 不可达；`business-backend/` 与 `business-mcp/config/` 已删除（git 已跟踪，可恢复）；`httpx` 依赖与 `endpoint` 分支已移除。

**回归**：core `600 tests OK`；business-mcp 逐文件 `19 + 23 + 6 = 48 passed`
（全量一次跑会触发宿主 Anaconda 的 `0xc0000139` mysql C 扩展崩溃，属环境问题）；前端受影响的 3 个测试文件 `3 passed`。

> 双轨已结束（2026-12-06）：`business-mcp` 只加载 `interfaces.yaml`（`sql` 声明）；`config/tools.yaml`、
> `endpoint` REST 分支、`httpx` 依赖、`BUSINESS_API_BASE` 与 `business-backend`(8080) 全部下线。
> **接口由用户在前端「数据库配置 → 接口」自行设计生成**；存量 `data_engines.yaml` 的映射需按新接口重新配置。

### 代码审查与清理（2026-12-10）

**缺陷（已修 + 补单测）**：注释里的 `:name` 被当成真参数。

| 环节 | 修复前 | 修复后 |
|---|---|---|
| `sql_guard.validate`（core 校验） | 跳过注释 → `params=['p']` | 不变 |
| `sql_guard.bind`（探测绑定） | 只跳字符串，`-- 备注 :x` → 400「缺少参数值：x」 | 跳过 `--` / `/* */` |
| `sql_exec._bind_custom`（运行期绑定） | 只跳字符串，注释里的 `:q` 会被多绑一个 `%s`/NULL | 跳过 `--` / `/* */` |

复现：`SELECT id FROM t WHERE a = :p -- 备注 :x` 校验通过、探测/运行期 400。修复后三处同口径，
单测：`test_sql_guard.BindCase` 增 3 例（行注释 / 块注释 / 校验与绑定一致），
`test_custom_sql` 增 2 例（行注释 / 块注释不多绑参数）。

**顺带清理**（等价重构，无行为变化）：
- 删死代码 `sql_exec._PARAM_RE`（连带 `import re`）、`interface_schema._OTHER_STRING_TYPES`（注释移到生效的 `else` 分支）；
- 删 `probe_sql` 里未文档化的 `sql_params` 兜底（契约 §8.2 只认 `params`）；
- `params_of(root, originals)` 去掉从未生效的 `None` 默认值；
- NL→SQL 提示词的上限改由 `interface_schema.MAX_ROWS` 注入，不再硬编码 500；
- 前端：`interface-schema-view.paging`（无消费者）删除、`DbType` 按 012 契约用于请求体、`ConnectionFormModal` 去重端点字段判定。

**回归**：core `668 passed`；business-mcp `66 passed`；前端受影响 3 文件 `36 passed`（tsc 在数据库配置相关文件 0 错误）。

**未做（记录在案）**：`MAX_ROWS` / `DEFAULT_LIMIT` / `MAX_SQL_LEN` / `PARAM_TYPES` / 标识符正则
在 core 与 business-mcp 各有副本；三处 `:name` 扫描器也可收进 `mcp-shared` 一份。
两者都需同批重建两侧镜像，暂不合并——**改这些上限或正则时必须同批改两处**。

---

## 变更记录（2026-12-11）：接口投影统一「涉及表」口径

**问题**：自定义 SQL 接口在「查看接口」里「表」列恒为空 `—`。自定义分支落盘的是 `sql.tables`（sqlglot 解析出的多表），
而列表投影只读表型分支的 `sql.table`，两套形态各自拼装，投影与表存在性检查都漏掉了自定义分支。

**口径归一（不是补丁）**：

| 层 | 变化 |
|---|---|
| 领域层 | `services/interface_schema.source_tables(sql)` 成为「接口涉及哪些表」的唯一实现：表型取 `table`、自定义取 `tables`，去重保序；投影、存在性检查、缺失标注全部经它派生 |
| 投影 | `table: string` + `table_missing: boolean` → `tables: string[]` + `missing_tables: string[]`（列出具体缺哪张表）。缺省仍表示未知（表检查失败不得渲染成"已删除"） |
| 检查 | `list_interfaces` 的表存在性检查纳入自定义 SQL 的表清单（此前完全跳过） |
| 重新生成 | 自定义分支重新解析语句并刷新 `sql.tables` 与 `description`（表清单变化不再留下旧文案）；`_custom_description` 由生成/重新生成共用 |
| 前端 | `DatabaseInterface.tables/missing_tables`；「表」列按数组渲染 tag，缺失的表标红并加「已删除」，多表可读 |
| 契约 | `contracts/rest-api.md`（示例 + TS 接口 + 字段说明）、`data-model.md §8` 同步 |

**回归**：core `698 passed`（新增 2 条：自定义投影带表、重新生成刷新表与文案）；前端 `database-config` 11 文件全绿；
`tsc --noEmit` 0 错误；真实数据验证 `GET /api/database-connections/test/interfaces` 中 `query_custom` 返回
`tables: ["inventory"]`；core 与 frontend 镜像已重建并重启。
