# Tasks: 人机定稿 · 阶段分片加载与服务端阶段状态机（第二档）

**Input**: Design documents from `specs/018-stage-sharding/`
**Prerequisites**: `plan.md`、`spec.md`、`research.md`、`data-model.md`、`contracts/http-api.md`、`contracts/stage-prompt.md`、`quickstart.md`
**Status**: 自动化任务已完成（T049 人工验收待执行）

**Tests**: 包含测试任务。项目宪章（`.specify/memory/constitution.md` v1.2.0）III 强制要求组件单测、端点集成测试（正常/异常/边界）与核心覆盖率 ≥80%；新前端模块测试同目录同名并登记 `frontend/vitest.config.ts` include；后端测试沿用 `core-backend/tests/` 平行树现状。

**Organization**: 按用户故事（US1~US5，优先级 P1→P2）分阶段，每阶段可独立验证；Phase 2 为所有故事的阻塞前置。

## 格式：`[ID] [P?] [Story] 描述`

- **[P]**：可并行（不同文件、无未完成依赖）
- **[Story]**：仅用户故事阶段任务带 `[US1]`~`[US5]`；Setup / Foundational / Polish 不带
- 每条任务都写明精确文件路径

## 路径约定

- 后端：`core-backend/`（`prompts/`、`services/`、`routers/`、`tests/`、`main.py`、`config.py`）
- 前端：`frontend/src/`（`api/threads.ts`、`components/Design/`），测试与源文件同目录同名

---

## Phase 1: Setup（共享准备）

**Purpose**: 确认现有基线可运行、无新增依赖，明确拆分前状态。

- [X] T001 运行基线验证并记录：在 core-backend 执行 `python -m pytest tests/ -q`，在 frontend 执行 `npx vitest run src/components/Design/ConversationChat.test.tsx`，记录 core-backend/tests/ 与 frontend/src/components/Design/ConversationChat.tsx 现状（行数与通过情况）；确认本特性不新增任何第三方依赖（对照 specs/018-stage-sharding/plan.md 技术上下文）

---

## Phase 2: Foundational（阻塞前置：阶段定义、状态机、存储、提示词组装、契约类型）

**Purpose**: 建立阶段单一来源、纯函数状态机、锁内存储入口、提示词组装模块、HTTP 路由骨架与前端类型/纯函数。所有用户故事依赖本阶段。

**CRITICAL**: 本阶段完成前不能开始任何用户故事。

- [X] T002 新建 core-backend/prompts/shared_rules.py：从 core-backend/prompts/analysis.py 迁出 `RULE_OBJECT_DIRECTION`、`RULE_BEHAVIOR_PARAMS`、`RULE_INHERITANCE_CHAIN`、`RULE_CQ_COVERAGE`、`SHARED_RULES` 与公开函数 `compose_rules(text)`，规则文案逐字保持不变（2A/2B 命名对齐、行为返回结构前缀规则冻结）；
- [X] T003 新建 core-backend/prompts/stages.py：定义 `StageDefinition`（id/name/unit/goal/entry/exit/focus/prompt）、`STAGES`、`STAGE_IDS`、`get_stage`、`serialize_stage_definitions`、`build_stage_prompt(stage_id, *, catalog_text=None)`；11 阶段 id 为 `阶段0`~`阶段6`，阶段片段从 core-backend/prompts/analysis.py 各阶段块迁移并保持语义不变；`build_stage_prompt` 替换 `{RULE_*}` 占位符、仅阶段4A注入 `{common_functions_catalog}`、校验无残留占位符、缺失或非法 stage_id 抛 `errors.InternalError("阶段定义缺失")`（依赖 T002）
- [X] T004 重构 core-backend/prompts/analysis.py：仅保留 `ANALYSIS_STABLE_PROMPT`（新增 `# 阶段总览` 列表，删除 `## 阶段定稿（强制，贯穿所有阶段）` 整节及各阶段执行块）、`GRILLING_PROMPT`（删除对 `ANALYSIS_SYSTEM_PROMPT`《推进与状态追踪》与定稿轮的引用，改为当前焦点阶段口径）、`VALIDATION_SYSTEM_PROMPT`、`VALIDATION_PROMPT_TEMPLATE`（`compose_rules` 取自 shared_rules）、`TITLE_SUMMARIZE_PROMPT`；删除 `ANALYSIS_SYSTEM_PROMPT`；同步 core-backend/prompts/__init__.py 与 core-backend/config.py 重导出列表（依赖 T002、T003）
- [X] T005 新建 core-backend/services/stage_state.py（纯函数，不依赖存储/HTTP）：`initial_state`、`normalize_thread`（补齐 stage_state/消息 stage/invalidated 并按不变量修复，返回 `(thread, changed)`）、`apply_action(state, action, *, stage=None, from_stage=None)`（start/advance/modify 正常路径与幂等重放、400/409 领域异常）、`next_stage_of`、`stage_index`、消息批量失效标记辅助；严格实现 data-model.md §4 与不变量 1~6（依赖 T003）
- [X] T006 修改 core-backend/services/thread_store.py：新增公共 `mutate_thread(thread_id, mutator)`（写锁内读-归一-调 mutator-写回，异常不改写）；`create_thread`/`create_versioned_thread` 写入初始 `stage_state`；`load_thread`/`get_thread` 加载时调用 `stage_state.normalize_thread` 并在变化时原子落盘（依赖 T005）
- [X] T007 新建 core-backend/services/stage_flow.py：阶段动作编排 `run_action(thread_id, action, *, revision, stage=None, from_stage=None)`——经 `thread_store.mutate_thread` 调用 `stage_state.apply_action`，modify 正常路径批量标记新失效阶段消息 `invalidated=true`，返回 `{stage_state, next_stage}`；进程内线程忙碌登记 `begin_chat(thread_id)`/`end_chat(thread_id)`/`assert_idle(thread_id)`（RLock + set，冲突抛 `errors.ResourceConflictError(409)`）（依赖 T006）
- [X] T008 [P] 新建 core-backend/services/stage_prompt.py：`build_system_prompt(thread, *, grilling=False, summary_text="", ontology_refs_text="", draft_refs_text="", catalog_text=None)` 严格按 `contracts/stage-prompt.md` §4 顺序组装（稳定前缀→阶段片段→当前焦点块→引用→草稿→拷问→摘要）、`build_focus_block(stage, state)`（含重做状态行）、`estimate_system_prompt_tokens(stage_state, *, grilling=False, catalog_text=None)`；当前阶段只取自 `thread["stage_state"]["current_stage"]`（依赖 T003、T004）
- [X] T009 [P] 新建 core-backend/routers/stage.py：`POST /api/threads/{thread_id}/stage`，解析 `{action, revision, from_stage?, stage?}`，校验 action 合法，调用 `stage_flow.run_action`，返回 `{stage_state, next_stage}`；不在路由层操作文件或访问私有符号（依赖 T007）
- [X] T010 修改 core-backend/routers/threads.py：`GET /{thread_id}` 响应增加 `stage_state` 与 `stages`（`stages.serialize_stage_definitions()`）；确认 `POST ""` 创建线程经服务层已带初始阶段状态；其余端点结构不变（依赖 T003、T006）
- [X] T011 修改 core-backend/main.py 与 core-backend/routers/__init__.py：导出并注册 `stage_router`（依赖 T009）
- [X] T012 修改 core-backend/services/context_compactor.py：删除固定 `_system_prompt_tokens` 与 `lru_cache` 缓存，改用 `stage_prompt.estimate_system_prompt_tokens(thread["stage_state"], grilling=...)` 计算系统提示词占用；引用/草稿/摘要仍按线程分别计入（依赖 T008）
- [X] T013 [P] 修改 frontend/src/api/threads.ts：新增 `StageState`、`StageDefinition`、`StageAction`、`StageActionResult` 类型；`Thread` 增加 `stage_state`、`stages`，`ThreadMessage` 增加 `stage?`、`invalidated?`；新增 `stageAction(threadId, payload)` 调用 `POST /api/threads/{id}/stage`；`exportThread` 入参加 `revision`、返回类型扩展 `{message, path, filename, stage_state, next_stage}`；核对 frontend/src/api/client.ts 的重导出（若有）
- [X] T014 新建 frontend/src/components/Design/conversation-stage.ts：纯函数 `stageIndex`、`nextStageOf`、`findStage`、`stageStatusOf(stage, state, viewingStage)`（返回 `current|done|viewing|invalid|locked`）、`isInputLocked`、`canExport`、`canValidate`、`canToggleSelect`、`laterStages`（依赖 T013）
- [X] T015 [P] 新建 frontend/src/components/Design/conversation-stage.test.ts：覆盖 5 种阶段条状态优先级、输入锁定（查看态/未开始/已导出）、导出与验证可用条件、选中有效性（失效/删除/查看态）、后续阶段列表（依赖 T014）
- [X] T016 [P] 新建 core-backend/tests/test_stage_state.py：覆盖初始状态、start/advance/modify 正常与非法分支、幂等重放（advance 形态判别、modify 最终阶段边界）、revision 冲突 409、归一化（无 stage_state/缺消息 stage/非法值/不变量修复）、不变量断言（依赖 T005）

**Checkpoint**: 阶段模型、存储入口、提示词组装与前端类型/纯函数就绪，可并行开展各用户故事。

---

## Phase 3: User Story 1 - 每个阶段开始前先说明「要做啥」，确认后才开始对话（Priority: P1）

**Goal**: 阶段说明前置 + 输入锁定 + `start` 解锁 + `chat` 服务端门禁 + 按当前阶段组装系统提示词。

**Independent Test**: 新建线程或推进到某阶段后展示阶段说明且输入/导出禁用，`/chat` 返回 400；点「开始本阶段对话」后解锁、消息落盘带阶段归属，刷新后不再要求重新开始；系统提示词为该阶段分片。

### Implementation for User Story 1

- [X] T017 [US1] 修改 core-backend/routers/chat.py：`_build_system_message` 改为委托 `stage_prompt.build_system_prompt(thread, ...)`（传入线程阶段状态，移除直接引用 `ANALYSIS_SYSTEM_PROMPT`）；`_langchain_stream` 接收 `stage_state`；`/chat` 在追加消息前执行 `stage_flow.assert_idle`、`intro_shown == false` 返回 400「请先点击「开始本阶段对话」」、阶段定义缺失返回 500；生成期间 `stage_flow.begin_chat/end_chat`（try/finally）；追加消息带 `stage=current_stage`、`invalidated=false`；SSE 字段不变（依赖 T007、T008、T011）
- [X] T018 [US1] 新建 core-backend/tests/test_stage_api.py（US1 部分）：FastAPI 集成测试 GET 线程含 `stage_state` 与 11 项 `stages`；`POST /stage` start 成功/幂等 200/版本过期 409；`POST /chat` 在 `intro_shown=false` 时 400 且不追加消息、start 后可进入生成路径（打桩 LLM 流）；创建线程即含初始阶段状态（依赖 T017）
- [X] T019 [P] [US1] 新建 frontend/src/components/Design/StageStepper.tsx 与同目录 StageStepper.test.tsx：按 `stages` 渲染 11 阶段按钮，5 种状态样式与文案、`aria-current`/`aria-disabled`、禁用原因 title、键盘可达、点击回调向上抛出；测试覆盖各状态渲染与点击回调（依赖 T014、T015）
- [X] T020 [P] [US1] 新建 frontend/src/components/Design/StageIntroCard.tsx 与同目录 StageIntroCard.test.tsx：展示当前阶段 goal/entry/unit/exit 与「开始本阶段对话」按钮（loading 三态、键盘可达）；测试覆盖文案渲染与点击触发（依赖 T014）
- [X] T021 [US1] 修改 frontend/src/components/Design/ConversationChat.tsx：加载线程时保存 `stageState`/`stages`；渲染 StageStepper 与 StageIntroCard；`!intro_shown` 时锁定输入与发送、仅禁用「导出需求」（「验证」可用性只取决于是否存在有效选中且非查看态，不因 `intro_shown` 禁用）并给出说明；点「开始本阶段对话」调用 `stageAction(id, {action:'start', revision})`（提交期间按钮 loading + disabled、失败 `message.error` 展示服务端 message 且不改本地阶段状态）并更新阶段状态；`refreshThread` 同步阶段状态；阶段说明未展示不调用 `/chat`（依赖 T013、T014、T017、T019、T020）
- [X] T022 [US1] 修改 frontend/src/components/Design/ConversationChat.test.tsx：mock 的 `getThread` 返回含 `stage_state`/`stages` 的线程 fixture；新增 US1 场景——说明展示时输入锁定、「导出需求」禁用而「验证」在有有效选中时仍可用（验证不依赖 `intro_shown`/阶段状态）、点击开始后解锁并发送（提交中 loading、失败提示且不改阶段状态）、刷新后按 `intro_shown` 恢复、阶段说明文案来自服务端 `stages`（依赖 T021）

**Checkpoint**: US1 独立可用——阶段说明前置、开始解锁、服务端拒绝对话与阶段分片提示词生效。

---

## Phase 4: User Story 2 - 严格按顺序推进；导出需求即阶段结束并询问是否进入下一阶段（Priority: P1）

**Goal**: 导出单选校验与原子事务、`advance` 顺序推进、导出成功弹窗确认下一阶段、取消停留与手动推进、最终阶段全流程结束。

**Independent Test**: 从阶段1B 逐阶段推进到阶段6；未选中不能导出；导出成功弹出下一阶段确认，取消停留可手动推进；阶段6 导出提示全流程结束；非法/失败导出不改阶段状态。

### Implementation for User Story 2

- [X] T023 [US2] 新建 core-backend/services/thread_export.py：实现 `export_thread(thread_id, *, ontology_name, content, selected_indices, revision)`，在 `thread_store.mutate_thread` 锁内完成 data-model.md §4 export 全部校验（busy→409、revision→409、intro_shown、exported_current、恰一条未删除未失效助手消息、本体名/内容/版本校验复用 `build_export_doc_name`），沿用现有 markdown 生成与 `write_requirement_md`/`mark_documented`，写文件后置 `exported_current=true`、`revision+=1` 并写回；写回失败时恢复旧文件并抛出原异常；返回 `{message, path, filename, stage_state, next_stage}`，不自动推进（依赖 T007、T006）
- [X] T024 [US2] 修改 core-backend/routers/chat.py：`/export` 移除内联实现改为调用 `thread_export.export_thread`（传递 body 的 `ontology_name`、`content`、`selected_indices`、`revision`）；`/validate` 增加所选下标必须指向存在、未删除、未失效助手消息的校验（否则 400），其余逻辑不变（依赖 T023）
- [X] T025 [US2] 新建 core-backend/tests/test_stage_flow.py（US2 部分）：经临时线程目录验证导出成功原子更新（文件存在 + `exported_current=true` + revision 递增）、写文件失败与线程写回失败回滚、busy 时导出 409、advance 前置条件（未开始/未导出/非相邻/最终阶段）与幂等重放、advance 自动解除下一阶段失效（依赖 T023、T007）
- [X] T026 [US2] 追加 core-backend/tests/test_stage_api.py（US2 部分）：`/export` 成功响应含 `filename`、`stage_state`、`next_stage` 且同名覆盖；失败分支（未选、多选、已删除、已失效、空内容、保留名 data、超长、含分隔符、版本为空、已导出阶段重复导出）均 400 且阶段状态不变；`/validate` 失效消息 400（依赖 T024）
- [X] T027 [P] [US2] 新建 frontend/src/components/Design/ConversationExportModal.tsx 与同目录 ConversationExportModal.test.tsx：本体名只读、内容必填（占位「例如：行为」）、版本只读、提示「已选中 1 条助手回复 · 同名文件将覆盖 · 导出后请到需求汇总查看」、前端校验（空/保留名 data/长度>120/路径分隔符）与 warning、确认 loading；测试覆盖字段、校验与确认回调（依赖 T013）
- [X] T028 [P] [US2] 新建 frontend/src/components/Design/ConversationValidateModal.tsx 与同目录 ConversationValidateModal.test.tsx：验证结果弹窗（复用现有 validate 展示字段与打开/关闭行为）；测试覆盖渲染与关闭（依赖 T013）
- [X] T029 [P] [US2] 新建 frontend/src/components/Design/StageNoticeCard.tsx 与同目录 StageNoticeCard.test.tsx（US2 变体）：实现「已导出待推进」（展示「进入下一阶段 · {next}」按钮）与「全流程结束」（最终阶段、无入口）两种变体，props 显式类型、按钮 loading/禁用；测试覆盖两变体渲染与回调（依赖 T014）
- [X] T030 [US2] 修改 frontend/src/components/Design/ConversationChat.tsx：助手消息增加 ○/✓ 单选按钮（`aria-label`、`aria-pressed`，失效/查看态禁用，选中即 toggle）；未选中时「导出需求」「验证」禁用并提示「请先点击助手回复右下角的 ○ 选中内容」；底部提示文案；接入 ConversationExportModal 与 ConversationValidateModal；导出成功后 `message.success('文档已生成: ' + filename)`、清空选中、以返回 `stage_state` 更新；`next_stage` 非空弹「需求已导出 · 是否进入下一阶段？」（确认调 `advance`，取消停留并展示 StageNoticeCard 待推进变体），为空弹全流程结束提示；手动「进入下一阶段」调 `advance` 并重置说明；`exported_current` 为真时输入与发送保持锁定、导出禁用，存在下一阶段时点击已完成阶段提示先进入下一阶段；导出与推进请求进行中 loading + disabled、失败 `message.error` 展示服务端 message 且不改本地阶段状态（依赖 T024、T027、T028、T029、T021）
- [X] T031 [US2] 修改 frontend/src/components/Design/ConversationChat.test.tsx：新增 US2 场景——未选禁用原因、选择/取消、导出弹窗校验与成功 toast、导出后弹出下一阶段确认（确认/取消两路）、取消停留后输入与发送锁定且已完成阶段点击提示先进入下一阶段、手动「进入下一阶段」推进、阶段6 导出全流程结束、导出失败不结束阶段（依赖 T030）

**Checkpoint**: US2 独立可用——单阶段导出原子结束阶段、仅相邻推进、确认弹窗与取消停留。

---

## Phase 5: User Story 3 - 已完成阶段可回退查看；选择修改并确认则后续阶段全部失效、从该阶段重做（Priority: P1）

**Goal**: 已完成阶段点击二选一（仅查看/修改）、仅查看只读瞬态、修改确认后立即失效后续阶段并截断重做、失效消息保留不可选。

**Independent Test**: 阶段6 导出后点击阶段0：仅查看不改状态、输入锁定、刷新回当前；修改并确认后阶段1A~6 失效、当前回到阶段0、消息带已失效不可选；逐阶段重做自动解除失效恢复完成。

### Implementation for User Story 3

- [X] T032 [US3] 追加 core-backend/tests/test_stage_flow.py（US3 部分）：modify 将目标之后阶段消息批量置 `invalidated=true` 并落盘、目标阶段消息保持有效、顺序推进进入失效阶段时仅解除阶段失效且旧消息仍失效（不可逆）、阶段6 修改边界（无后续阶段）与幂等重放不产生副作用差异（依赖 T007、T025）
- [X] T033 [US3] 追加 core-backend/tests/test_stage_api.py（US3 部分）：`/stage` modify 正常 200（校验 `invalidated_stages`、`done_stages` 截断、`intro_shown=false`、`exported_current=false`、`revision` 递增）、重做中目标阶段已在 `done_stages` 且已开始对话时再次 modify 当前阶段走正常路径（见 spec.md 边界情况）、修改已失效/未完成/不存在阶段 400、版本过期 409、重放 200 幂等（依赖 T009、T018）
- [X] T034 [P] [US3] 新建 frontend/src/components/Design/ConversationMessages.tsx 与同目录 ConversationMessages.test.tsx：渲染消息列表（阶段标签、删除态、已失效标记）、助手消息 ○ 单选按钮（不可选条件）、查看态只读；测试覆盖失效标记、按钮禁用与回调（依赖 T013、T014）
- [X] T035 [US3] 扩展 frontend/src/components/Design/StageNoticeCard.tsx 与 StageNoticeCard.test.tsx：增加「只读查看中」变体（`返回当前阶段`、`修改本阶段（后续阶段失效）` 按钮与回调）及对应测试（依赖 T029）
- [X] T036 [US3] 修改 frontend/src/components/Design/ConversationChat.tsx：接入 ConversationMessages；已完成阶段点击按规则分流（已导出且存在下一阶段 → 提示先进入下一阶段；失效 → 提示需按顺序重做；未解锁 → 提示不可跳跃；否则弹「取消 / 仅查看 / 修改（后续阶段失效）」）；仅查看进入瞬态 `viewingStage`（锁定输入与导出、清空选中、显示 StageNoticeCard 查看变体）；修改弹确认框逐一列出 `laterStages(stage)` 名称，确认后调用 `stageAction('modify', {revision, stage})`、清空选中/退出查看态/展示目标阶段说明/提示修改结果；修改与查看相关操作进行中 loading + disabled、失败 `message.error` 展示服务端 message 且不改本地阶段状态（依赖 T034、T035、T030）
- [X] T037 [US3] 修改 frontend/src/components/Design/ConversationChat.test.tsx：新增 US3 场景——点击已完成阶段二选一、仅查看不改状态且刷新回当前、修改确认列出后续阶段并调用 modify、修改生效后失效阶段不可点击与消息不可选、返回当前阶段/修改本阶段按钮（依赖 T036）

**Checkpoint**: US3 独立可用——查看态、修改失效、顺序重做恢复完整；US1~US3 核心流程可全部手工走通。

---

## Phase 6: User Story 4 - 每轮只加载当前阶段提示词片段，不保留旧版全量提示词回退（Priority: P1）

**Goal**: 验证并锁定阶段分片提示词的组成、互斥、同源性、按阶段动态 token 估算与存量线程统一归一（无旧全量模式）。

**Independent Test**: 阶段1B/阶段4B/阶段6 系统提示词只含稳定前缀 + 本阶段片段 + 当前焦点，无非本阶段专属规则；阶段4A 才注入目录；token 估算随阶段变化；存量无线程状态数据归一为阶段0并按分片运行。

### Implementation for User Story 4

- [X] T038 [P] [US4] 新建 core-backend/tests/test_stage_prompt.py：断言组装顺序（前缀→阶段片段→焦点→引用→草稿→拷问→摘要）、各阶段片段互斥（标志性语句不串阶段）、阶段4A 含公共函数目录且其他阶段不含、阶段6 含共享规则引用与对前序阶段核对条目、`build_stage_prompt` 残留占位符/未知阶段抛 500 类错误、`estimate_system_prompt_tokens` 阶段间差异且阶段4A>阶段1B；断言 SC-001 预算——典型阶段（阶段1B/阶段4B）组装后的系统提示词（稳定前缀 + 阶段片段 + 焦点）估算 ≤ 6,500 tokens 且相对基线 14,042 tokens 下降 ≥ 50%；验证缺 `stage_state` 的线程经 `normalize_thread` 后按阶段0片段组装提示词且不出现全量模式（依赖 T004、T008）
- [X] T039 [US4] 修改 core-backend/tests/test_chat_system_prompt.py 与 core-backend/tests/test_draft_refs.py：适配 `_build_system_message` 新签名（接收线程阶段状态/阶段 id）与 `stage_prompt` 委托，保留引用/草稿/摘要位置断言，新增「阶段切换后系统提示词切换且不混入其他阶段」；将 test_draft_refs.py 中 `mock.patch.object(context_compactor, "_system_prompt_tokens", ...)` 替换为对公开函数 `stage_prompt.estimate_system_prompt_tokens` 的打桩/调用（不得再引用私有符号）（依赖 T017）
- [X] T040 [US4] 修改 core-backend/tests/test_ontology_prompt.py 与 core-backend/tests/test_context_compactor.py：适配 `RULE_*` 来自 `prompts.shared_rules`（经重导出）、删除 `ANALYSIS_SYSTEM_PROMPT` 相关断言，改为断言稳定前缀 + 分片与 `plan_compaction` 系统提示词估算随 `stage_state` 变化；将 test_context_compactor.py 中对 `cc._system_prompt_tokens()` 的调用改为公开 `stage_prompt.estimate_system_prompt_tokens(...)`（移除 `lru_cache` 固定全量估算相关断言，不得引用私有符号）（依赖 T012、T004）

**Checkpoint**: 提示词分片契约逐项可验证，无旧全量回退分支。

---

## Phase 7: User Story 5 - 阶段状态持久化、刷新可恢复，并发动作互不覆盖（Priority: P2）

**Goal**: 持久化恢复、幂等、乐观并发冲突、导出一致性、查看态/选中项瞬态、存量数据加载归一。

**Independent Test**: 推进并导出后新页面打开状态一致；重复动作幂等；双窗口旧 revision 提交被 409 拒绝；导出失败不结束阶段；刷新不保留查看态与选中。

### Implementation for User Story 5

- [X] T041 [US5] 追加 core-backend/tests/test_stage_api.py（US5 部分）：多动作后 GET 恢复当前/已完成/失效/`intro_shown`/`exported_current`/`revision`；重复 start/advance/modify 幂等；两客户端同一旧 revision 不同动作先后提交后到者 409 且状态不变；无 `stage_state`/无消息 `stage` 的线程 GET 后归一为阶段0 并已落盘（依赖 T024、T017）
- [X] T042 [US5] 追加 core-backend/tests/test_stage_flow.py（US5 部分）：`normalize_thread` 变化落盘与无变化不写盘、`mutate_thread` 并发串行与异常不改写、busy 登记下 stage/export 409、生成结束释放后可操作（依赖 T007、T023）
- [X] T043 [US5] 修改 frontend/src/components/Design/ConversationChat.tsx：阶段动作与导出调用统一处理 409/400 错误——409 提示「线程阶段状态已变化，请刷新后重试」并重新加载线程、400 展示服务端 message 且不改本地阶段状态；统一维护开始/推进/修改/导出提交期 loading + disabled 防重状态（由各动作入口复用）（依赖 T036）
- [X] T044 [US5] 修改 frontend/src/components/Design/ConversationChat.test.tsx：新增 US5 场景——重新加载线程恢复阶段状态并清空查看态与选中、409 冲突提示并重新加载、按钮提交中重复点击不重复请求（依赖 T043）

**Checkpoint**: 所有用户故事独立且协同可用，并发与恢复语义受测试保护。

---

## Phase 8: Polish & Cross-Cutting Concerns

**Purpose**: 覆盖率门禁登记、文件规模/类型检查、全量回归、契约核对与手工验收。

- [X] T045 更新 frontend/vitest.config.ts：在覆盖率 include 白名单登记新模块（frontend/src/components/Design/conversation-stage.ts、StageStepper.tsx、StageIntroCard.tsx、StageNoticeCard.tsx、ConversationMessages.tsx、ConversationExportModal.tsx、ConversationValidateModal.tsx），确认阈值 80 配置不变（依赖 T021、T030、T036）
- [X] T046 检查并修正文件规模与类型规范：frontend/src/components/Design/ConversationChat.tsx 拆分后 ≤500 行，后端新增/修改模块（prompts/stages.py、services/stage_state.py、services/stage_flow.py、services/stage_prompt.py、services/thread_export.py、routers/stage.py）≤500 行；前端新增代码无 `any`、props/状态显式类型（依赖 T036）
- [X] T047 运行全量验证并修复失败：core-backend 执行 `python -m pytest tests/ -q`；frontend 执行 `npx tsc --noEmit` 与 `npx vitest run`（含覆盖率阈值检查）（依赖 T039、T040、T041、T042、T044、T045、T046）
- [X] T048 契约与遗留核对：用 `rg "ANALYSIS_SYSTEM_PROMPT|阶段定稿|定稿轮|_system_prompt_tokens" core-backend/prompts core-backend/services core-backend/routers core-backend/config.py` 确认零命中（无例外，含 `GRILLING_PROMPT` 内旧引用与旧缓存函数）；核对 routers 未直接 `open(`/`Path.write_text`/私有多名下划线访问；核对 frontend/src/api/threads.ts 类型字段名与 contracts/http-api.md §6 完全一致（依赖 T004、T024）
- [ ] T049 人工验收门禁（不纳入 CI/无人环境；**待人工执行**）：按 specs/018-stage-sharding/quickstart.md 执行 10 步手工验收（需启动 core-backend 与 frontend），逐项记录通过结果；未通过项按归属回到对应任务修复——阶段说明/开始/门禁回 T021~T022，导出/推进回 T030~T031，查看/修改失效回 T036~T037，并发冲突/恢复回 T043~T044（依赖 T047、T048）
- [X] T050 [P] 整理模块 docstring 与注释：更新 core-backend/routers/chat.py、routers/threads.py、routers/stage.py、services/thread_store.py、services/context_compactor.py 的模块说明（移除「阶段定稿轮/全量提示词」旧描述），保持中文注释风格（依赖 T048）

---

## Dependencies & Execution Order

### Phase Dependencies

- **Phase 1 Setup（T001）**：无依赖，可立即开始
- **Phase 2 Foundational（T002~T016）**：依赖 T001，**阻塞所有用户故事**
- **Phase 3 US1（T017~T022）**：依赖 Phase 2；后端（T017/T018）与前端（T019~T022）可并行推进（T021 依赖 T019/T020）
- **Phase 4 US2（T023~T031）**：依赖 Phase 2 与 US1 的 T021（ConversationChat 集成基础）；后端 T023~T026 与前端弹窗 T027~T029 可并行
- **Phase 5 US3（T032~T037）**：依赖 Phase 2；前端 T036 依赖 T030（US2 已改好 ConversationChat 选择/弹窗/推进逻辑）
- **Phase 6 US4（T038~T040）**：依赖 Phase 2 与 T017（chat 入口切换）；测试任务彼此独立可并行
- **Phase 7 US5（T041~T044）**：依赖 T024（导出）与 T036（前端阶段交互完成）；后端测试 T041/T042 可与前端 T043/T044 并行
- **Phase 8 Polish（T045~T050）**：依赖所有故事完成；T047 依赖全部实现与测试任务

### 用户故事依赖

- **US1（P1）**：Foundational 后即可开始；是 US2/US3 前端集成的直接前置
- **US2（P1）**：Foundational 后开始；前端编排依赖 US1 的 T021（同一文件 `ConversationChat.tsx`，需顺序修改）
- **US3（P1）**：Foundational 后开始；后端 modify 能力已在 T005/T007 完成，本阶段以测试与前端为主；前端编排依赖 US2 的 T030
- **US4（P1）**：Foundational 与 T017 后以测试锁定契约；与 US1~US3 实现无文件冲突（独立测试文件），可并行
- **US5（P2）**：依赖 US2/US3 前端编排完成（T036）；以恢复/并发测试与 409 处理为主

### 故事内顺序

- 测试与实现任务按 tasks 编号顺序执行；T017 先于 T018，T023 先于 T024/T025，T036 先于 T037，T043 先于 T044
- 前端 `ConversationChat.tsx` 被 T021 → T030 → T036 → T043 顺序修改，**不得并行**

### Parallel Opportunities

- Phase 2：T002 先行后，T003/T005/T013 可并行准备；T008、T009、T015、T016 在各自依赖完成后可并行
- US1：T019 与 T020 可并行（不同组件与测试文件）
- US2：T027、T028、T029 三个弹窗/卡片组件可并行；后端 T023 与前端组件可并行
- US3：T034 与 T035 可并行
- US4：T038、T039、T040 可并行（不同测试文件）
- US5：T041/T042（后端测试）与 T043（前端）可并行

---

## Parallel Example: User Story 2

```bash
# 三项前端组件可同时开工：
Task: "新建 frontend/src/components/Design/ConversationExportModal.tsx 与 ConversationExportModal.test.tsx"
Task: "新建 frontend/src/components/Design/ConversationValidateModal.tsx 与 ConversationValidateModal.test.tsx"
Task: "新建 frontend/src/components/Design/StageNoticeCard.tsx 与 StageNoticeCard.test.tsx"

# 后端导出服务就绪后，接口与测试串行：
Task: "新建 core-backend/services/thread_export.py"
Task: "修改 core-backend/routers/chat.py：/export 委托 thread_export、/validate 失效校验"
Task: "新建 core-backend/tests/test_stage_flow.py 与追加 test_stage_api.py 的导出用例"
```

## Parallel Example: User Story 4

```bash
Task: "新建 core-backend/tests/test_stage_prompt.py"
Task: "修改 core-backend/tests/test_chat_system_prompt.py 与 test_draft_refs.py"
Task: "修改 core-backend/tests/test_ontology_prompt.py 与 test_context_compactor.py"
```

---

## Implementation Strategy

### MVP First（US1 + US2 + US3 为核心闭环）

1. 完成 Phase 1 Setup（T001）
2. 完成 Phase 2 Foundational（T002~T016）——状态机、存储、提示词组装、路由与前端类型
3. 依次完成 US1（T017~T022）、US2（T023~T031）、US3（T032~T037）
4. **STOP and VALIDATE**：按 quickstart.md 步骤 1~7 手工验证阶段说明→开始→导出→下一阶段→查看/修改失效→阶段6 回看
5. 再完成 US4（T038~T040）锁定提示词契约、US5（T041~T044）锁定并发与恢复
6. 最后 Phase 8 Polish（T045~T050）全量回归与覆盖率门禁

### Incremental Delivery

1. Foundational 完成 → 阶段状态机与接口骨架可用（后端单测 + 纯函数测试可验证）
2. US1 完成 → 阶段说明前置与开始对话、阶段分片提示词生效（可演示）
3. US2 完成 → 导出结束阶段、顺序推进、下一阶段弹窗（可演示完整单阶段闭环）
4. US3 完成 → 回退查看、修改失效、顺序重做（全流程闭环完成）
5. US4 完成 → 提示词分片与无旧回退契约回归受保护
6. US5 完成 → 刷新恢复、幂等与并发冲突受保护
7. Polish 完成 → 覆盖率门禁、类型检查、契约核对与手工验收通过

---

## Notes

- [P] 任务 = 不同文件、无未完成依赖；同一文件（尤其 `ConversationChat.tsx`、`test_stage_api.py`、`test_stage_flow.py`）的追加修改必须串行
- 不新增任何第三方依赖；不保留旧版全量提示词回退或旧会话只读模式
- 后端测试位于 `core-backend/tests/`：与章程「测试共置」条款的偏差已按治理程序在 plan.md「已知偏差与批准记录」中登记并获维护者批准（2026-12-31）；前端新模块必须进 `frontend/vitest.config.ts` include 白名单
- 测试不得引用其他模块的下划线私有符号（如 `context_compactor._system_prompt_tokens`、`_build_system_message` 按阶段约定调整后仅按其公开契约测试；更新既有测试时同步替换为 `stage_prompt` 公开函数）
- 每条任务完成后确认对应测试失败→通过状态（先写/更新测试再验收实现，避免占位测试）
- 涉及 LLM 流式、文件写入、时钟的测试一律打桩，不产生真实网络调用

---

## 实现验证记录（2026-12-31）

- 后端全量：`python -m pytest tests/ -q` → **1108 passed, 1 warning**（新增/重写 8 个测试文件共 138 项包含在内）。
- 前端全量：`npx vitest run --coverage` → **102 test files / 1044 tests passed**，覆盖率门禁通过（All files: stmts 98.22% / branch 89.29% / funcs 91.49% / lines 98.22%，四维阈值 80%）。
  - 新增模块覆盖率：`conversation-stage.ts` 100%、`StageStepper.tsx` 100%、`StageIntroCard.tsx` 100%、`StageNoticeCard.tsx` 100%、`ConversationMessages.tsx` 100%/96.72%、`ConversationExportModal.tsx` 100%/95.23%、`ConversationValidateModal.tsx` 100%、`useConversationStage.tsx` 100%（分支经死分支清理后复核）。
- 类型检查：`npx tsc --noEmit` 无错误；新增前端源码无 `any`。
- 规模：`ConversationChat.tsx` 490 行（≤500，拆出 `useConversationStage.tsx`、`ConversationHeader.tsx`、`ConversationComposer.tsx`、`StageChoiceModal.tsx`、`ConversationSummaryModal.tsx`）；后端新增模块均 ≤500 行。
- 遗留核对（T048）：`ANALYSIS_SYSTEM_PROMPT` / `阶段定稿` / `定稿轮` / `_system_prompt_tokens` 在 `core-backend/prompts`、`services`、`routers`、`config.py` 零命中（仅测试内反向断言出现）；routers 无 `open(` / `Path.write_text` / 私有多名下划线访问；`frontend/src/api/threads.ts` 字段与 `contracts/http-api.md` §6 一致。
- T049 人工验收：未在无人环境中执行，需启动 core-backend 与 frontend 后按 `quickstart.md` §2 逐项确认。

## 变更记录（2026-12-31）：失效消息与失效需求文档删除

- 需求：修改已完成阶段后，失效阶段的对话不再显示于聊天区，失效阶段导出的需求文档不再显示于需求汇总。
- 后端：
  - `stage_state.py` 移除 `mark_messages_invalidated`，新增 `remove_stage_messages`；`modify` 直接删除归属 `later` 阶段的消息；加载归一化丢弃历史残留 `invalidated == true` 消息并移除该字段。
  - `thread_export.py` 导出成功记录 `thread["stage_exports"][filename] = 当前阶段`；`_selected_message_content` 不再检查 `invalidated`。
  - `stage_flow.py` 的 `modify` 清理 `stage_exports` 中归属 `later` 的条目，线程落盘成功后经 `thread_store.delete_stage_doc` 删除对应 `.md` 与同名 `.yaml`（幂等重放同样清理残留）。
  - `routers/chat.py` 移除消息 `invalidated` 字段与校验，校验失败文案统一为「所选消息不存在或已删除」。
- 前端：`ThreadMessage.invalidated`、`ConversationMessages` 的「已失效」标记与禁用原因、`conversation-stage.ts` 的失效消息判定全部移除；更新 `ConversationChat.test.tsx`、`ConversationMessages.test.tsx`、`conversation-stage.test.ts`。
- 文档同步：`spec.md`、`data-model.md`、`contracts/http-api.md`、`plan.md`、`research.md`、`quickstart.md`。
- 验证：后端全量 1110 passed；前端 102 files / 1043 tests passed；`tsc --noEmit` 无错误；改动前端模块覆盖率（conversation-stage 100%、ConversationMessages 97.14%/94.44%）；Docker 前后端重建重启，`/` 与 `/api/threads/ontology-template/sections` 均 200。
