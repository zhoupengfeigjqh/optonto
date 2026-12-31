---
description: "Task list for 017-ai-draft post-revision (conflict localization & manual exclusion)"
---

# Tasks: AI 初稿 · 事后修改（冲突公理定位、人工排除与统一未决动作）

**Input**: Design documents from `/specs/017-ai-draft/`

**Prerequisites**: `spec.md`、`plan.md`（本功能无独立 research/data-model/contracts 文件，契约与决策表在 `plan.md`）

**Tests**: 按章程 III 强制覆盖（非可选）。引擎用 `pytest`（`ai-draft/app/test_*.py`）；core 用 `unittest`（`core-backend/tests/` 平行树，偏差已在 plan 登记）；frontend 用 `Vitest + jsdom`（与源文件同目录 `<模块>.test.ts(x)`）。

**Organization**：按用户故事分组（US1–US6）；编号严格递增；`[P]` = 不同文件、无依赖，可并行。依赖关系见文末。

## Path Conventions

多服务仓库：`ai-draft/`、`core-backend/`、`frontend/src/`、`frontend/vitest.config.ts`、`specs/017-ai-draft/`。

---

## Phase 1: Foundational（阻塞所有故事）

**Purpose**：共享契约常量、引擎纯函数模块（签名/枚举/定位）、core 请求解析与绑定模块、前端契约类型与 API 载荷；未完成前任何故事都无法端到端验证。

- [x] **T001** `ai-draft/contract.py`：追加 `EXCLUSION_REASONS`（`business_changed / wrong_source / modeling_error / other`）、`EXCLUSION_REASON_LABELS`、`MAX_EXCLUSIONS = 20`、`MAX_EXCLUSION_NOTE = 500`；不改动既有常量与 `determine_delivery`
- [x] **T002** [P] `ai-draft/app/test_stage_contracts.py`：断言原因码/标签/限额与契约形状（枚举稳定、最大值为 20/500）
- [x] **T003** `ai-draft/app/config.py`：新增 `CONFLICT_BUDGET_S`（默认 45，支持环境变量覆盖）、`CONFLICT_MAX_PROBES`（默认 16）、`CONFLICT_MAX_CANDIDATES`（默认 16）
- [x] **T004** `ai-draft/app/tools.py`：`hermit_consistency(xml, expectations=None, timeout=None)` 增加可选 `timeout` 透传 `run_offline`；默认行为逐字不变；`test_tools.py` 补超时透传用例
- [x] **T005** `ai-draft/app/exclusions.py`（新增，纯函数、无 IO）：`constraint_entries(answer)`（枚举关系基数/restrictions/subclasses/disjoints/equivalents/subproperties/inverses/characteristics）、`signature_of(kind, item)`（语义字段规范化哈希 16 hex，不含序号/运行 id）、`constraint_text(kind, item)`（确定性文本）、`remove_by_signatures(answer, signatures) -> (new_answer, matched)`、`exclusion_summary(item, kind)`；过滤不得改动原对象（深拷贝字段）
- [x] **T006** [P] `ai-draft/app/test_exclusions.py`（新增）：同结构跨答案签名一致、仅序号不同不变；关系 required+max 合为一个单位；过滤只移除目标条目且不改原对象；声明类（classes/object_properties/data_properties）不可被枚举为候选；枚举顺序固定为 `relations → restrictions → subclasses → disjoints → equivalents → subproperties → inverses → characteristics` 且同区保持原始顺序；文本确定性
- [x] **T007** `ai-draft/app/conflicts.py`（新增）：`locate_conflicts(answer, base_uri, probe, *, budget_s, max_probes, max_candidates, now=None) -> dict`；`probe(xml, timeout)` 注入（生产包装 `tools.hermit_consistency`）；按 T005 固定顺序取前 `max_candidates` 条候选条目；先单条反事实（移除后 `ok` 才算 candidate），无单条结果时在预算内做删除法求最小冲突集 `groups`；单条 + 组定位合计探测次数不超过 `max_probes`；返回 `{code, complete, detail, candidates, groups}`；预算/次数/候选上限耗尽立即停止，`complete=false`；探测异常按不可用降级
- [x] **T008** [P] `ai-draft/app/test_conflicts.py`（新增）：单冲突两候选均命中；移除仍冲突的不列候选；无单条候选时组定位（假探测模拟两公理冲突）；候选条目超过 `max_candidates` 时仅探测固定顺序前缀并置 `complete=false`；探测次数（单条 + 组）超过 `max_probes` 时停止且不继续调用探测；预算/次数超限 `complete=false` 且不继续调用探测；探测报错降级不抛出；`now` 注入时钟验证 45s 预算；探测调用耗时传入的是剩余预算
- [x] **T009** `core-backend/services/ai_draft_revisions.py`（新增，公开函数、纯逻辑、不依赖 HTTP）：`parse_exclusions(raw)`（JSON 字符串/列表解析、逐项校验、原因码、说明长度、`other` 必填、去重、≤20 条，全部抛 `UnprocessableError` 且文案按 plan 契约表）、`bind_exclusions(parent_snapshot, parent_request, submitted)`（严格以父稿 `conflict.candidates` / `groups[].axioms` 与 `parent_request.exclusions` 为唯一可信源，绑定签名与公理元数据、`source_run_id`，客户端附带文本/`locked` 等字段一律忽略；未知/过期签名、父稿无冲突/无候选、父稿运行中/legacy 统一按契约表 422）、`merge_inherited(parent_request, submitted)`（继承 ∪ 新增，继承项无需重复提交，重复签名 422）、`effective_exclusions(...)`（排序后的有效排除列表，供指纹/载荷/落库共用）、`prepare_submission(...)`（一次调用完成解析 → 父稿/新输入约束 → 绑定 → 继承合并 → 返回落库结构，`ai_draft.py` 只调用此函数）
- [x] **T010** [P] `core-backend/tests/test_ai_draft_revisions.py`（新增）：解析矩阵（非数组、缺字段、非法原因、超长、`other` 无说明、重复签名、超 20 条、`None/空` → 空列表）；绑定时客户端附带文本/`locked` 被忽略；继承合并顺序/去重；`source_run_id` 正确
- [x] **T011** `frontend/src/components/Design/ai-draft/types.ts`：新增 `ConflictCandidate`、`ConflictGroup`、`Conflict`、`Exclusion`、`Revision`、`Action`（kind 联合）；`Snapshot` 追加可选 `conflict? / exclusions? / actions? / revision?`；`Question` 追加可选 `exclusions?`；`constants.ts` 追加 `EXCLUSION_REASONS` 标签与校验常量（与 `contract.py` 同值）
- [x] **T012** `frontend/src/components/Design/ai-draft/api.ts`：新增 `ExclusionInput`（`signature/reason/note?`）；`ComposeInput` 追加 `exclusions?: ExclusionInput[]`；`buildRunFormData` 非空时追加 `form.append('exclusions', JSON.stringify(...))`；`api.test.ts` 补有无排除两种载荷
- [x] **T013** [P] `frontend/src/components/Design/ai-draft/revision-draft.ts`（新增，纯逻辑）+ `revision-draft.test.ts`：排除草稿状态（`signature -> {selected, reason, note}`）、`hasDirtyExclusions`、`validateExclusionDraft`（未选原因、`other` 无说明、超限）、`buildExclusionPayload`、`summarizeExclusionImpact`（仅事实性：已选数量/剩余候选/将重编译复检/可能仍需继续处理）、`buildChangeSummary`（规则变更 + 排除合并）
- [x] **T014** `frontend/vitest.config.ts`：登记 `src/components/Design/ai-draft/revision-draft.ts`（后续阶段新模块随各自任务追加）

**Checkpoint**：签名/过滤/定位/解析/绑定纯逻辑与前端类型、载荷、纯逻辑均有单测；尚未接入运行链路。

---

## Phase 2: User Story 1 - 冲突终态展示具体冲突公理（P1）

**Goal**：HermiT 冲突终态在快照、质量检查、报告诊断中出现具体候选/组；未定位时如实降级，不改变交付结论。
**Independent Test**：构造 `inconsistent` 终态，快照 `conflict.candidates` 含两条候选公理且 HermiT 通过后不触发。

- [x] **T015** `ai-draft/app/package.py`：仅在**最终发布前复检**单点（validate 阶段不触发定位）完成后读取 HermiT 最新检查；`kind=fail && code∈{inconsistent, unsatisfiable}` 时调用 `conflicts.locate_conflicts`（包装 `tools.hermit_consistency` 剩余超时，`now=time.monotonic`），写内部 `conflict.json`，发 `conflict.started/conflict.located` 事件；定位异常兜底为 `conflict` 空候选 + `complete=false`；不修改 `delivery` 与检查列表
- [x] **T016** [P] `ai-draft/app/test_engine.py`（扩展）：`inconsistent` 运行终态快照含候选；`tbox_guard`/`syntax_check`/`tool_unavailable` 不触发且 `conflict=null`；`validate` 阶段冲突不写 `conflict`、仅发布前复检触发定位；探测预算耗尽 `complete=false` 且交付状态不变；新稿仍冲突时重新定位产出新的 `conflict`（候选与父稿不同，不沿用父稿）
- [x] **T017** `ai-draft/app/package.py` `_final_snapshot`：输出 `conflict`（无则 `None`）与 `revision`（取自 `ctx.revision` 的副本，无则 `None`）；`initial_snapshot`/运行中快照不含未定义字段；`context._persist` 不覆盖终态字段
- [x] **T018** [P] `ai-draft/app/test_stage_contracts.py`：终态快照字段形状（`conflict = null` 或对象；阶段仍为 8 个）
- [x] **T019** `frontend/src/components/Design/ai-draft/ConflictSummary.tsx`（新增）+ `ConflictSummary.test.tsx`：质量检查只读冲突块（code/候选文本/来源/锁定标记/组提示/未定位原因与替代路径）+ 「去业务复核处理」回调；无冲突返回 `null`
- [x] **T020** `frontend/src/components/Design/ai-draft/RunView.tsx`：质量页渲染 `ConflictSummary`，点击跳转 `go('review', 'conflict')`；业务复核页顶部只读渲染同一冲突定位（复用只读展示，不含勾选/原因/确认等 US4 交互）；`RunView.test.tsx` 补质量页展示/无冲突不渲染/跳转断言，`ReviewPanel.test.tsx` 补顶部只读展示且无排除交互控件断言；登记 `ConflictSummary.tsx` 进 `vitest.config.ts`
- [x] **T021** [P] `core-backend/services/ai_draft_views.py`：确认 `decorate_snapshot/get_run` 原样透传 `conflict`（不改结构）；`core-backend/tests/test_ai_draft.py` 补快照透传与 `legacy` 快照无字段不报错断言

**Checkpoint**：冲突终态可见、可定位、可降级；尚未提供排除动作。

---

## Phase 3: User Story 2 - 人工排除生效为独立新稿，确定性重编译复检（P1）

**Goal**：排除请求 → 新稿；复用成立且本次相对父稿新增排除签名时零模型调用（可同时携带不改上下文的规则决策）；排除结果如实反映在交付与逐题结果中。
**Independent Test**：引擎端到端仅排除修订 `FakeClient.calls == []`，新稿 HermiT 通过、OWL 不含被排除条目；core 任务请求含 `exclusions` 与 `revision`。

- [x] **T022** `ai-draft/contract.py` `review_pending`：`status == "excluded"` 的规则不计入待确认；`test_rules.py` 补一例；既有规则语义不变
- [x] **T023** `ai-draft/app/axioms.py`：`derive_axioms(..., exclusions=None)` 在 `apply_reviews` 之后调用 `exclusions.remove_by_signatures` 过滤公理（按条目语义），将引用被排除公理的规则置 `status="excluded"`；写入 `derived["exclusion_notes"]`（命中/未命中），保持既有返回结构
- [x] **T024** `ai-draft/app/normalizers.py` + `agents.py`：`stage_axioms` 传 `ctx.exclusions`；`normalize_answer`/生成路径与修正循环每次规范化后重新过滤排除项（`base_answer` 复用路径同样生效），保证 AI 修正无法恢复被排除公理；`test_axioms_matrix.py`/新增用例断言模型修正含被排除公理时仍被过滤
- [x] **T025** `ai-draft/app/context.py`、`main.py`、`workflow.py`：`RunContext` 读取 `payload.exclusions` 与 `payload.revision`，`_dependencies` 纳入二者；`main._execute` 透传；`revision.kind == "exclusions"` 时 validate 的 `allow_correction=False`，且要求 `reused_from` 非空、复用产物齐全，否则抛 `StageError("invalid_revision", ...)` 显式失败（不调用模型）；`ctx._persist` 保留 `revision`
- [x] **T026** `core-backend/services/ai_draft.py` + `routers/ai_draft.py`：路由 JSON/表单分支读取 `exclusions`；`create_run` 调用 `ai_draft_revisions.prepare_submission` 一次完成解析/父稿与新输入约束/绑定/继承合并，`_persist_and_enqueue` 落库 `request.exclusions`；`_request_fingerprint` 纳入 `effective_exclusions`（排序）；`rerun` 沿用 `request.exclusions`；复用既有幂等/重复任务逻辑；`ai_draft.py` 保持 ≤500 行（严格逻辑留在 `ai_draft_revisions`）
- [x] **T027** `core-backend/services/ai_draft_payload.py`：`build_payload` 输出 `exclusions`（`effective_exclusions`）；在既有 `reuse` 兼容成立且本次相对父请求**新增了排除签名**（`submitted` 非空且含不在父请求继承集合中的签名；可同时携带不改变 `review_context` 的规则决策）时输出 `revision={"kind": "exclusions", "source_run_id": reuse_source}`；无新增排除、或复用不成立时 `revision=None`；不改变既有 `reuse` 判定条件
- [x] **T028** [P] `core-backend/tests/test_ai_draft.py`（扩展）：`/runs` 提交仅排除 → 请求记录含 `exclusions`；引擎载荷（打桩 `engine_client.execute` 或捕获 `build_payload`）含 `exclusions` 与 `revision.kind="exclusions"`、复用了 7 份产物；带不改变上下文的规则决策 + 新增排除 → 仍为确定性修订；带改变上下文的语义决策 + 排除（复用不成立）→ `revision=None` 且载荷仍含 `exclusions`；相同请求重复命中 duplicate；同幂等键不同排除 → 409；`rerun` 沿用排除
- [x] **T029** [P] `ai-draft/app/test_engine.py`（扩展）：仅排除修订端到端（假模型客户端 + 假离线工具）：`FakeClient.calls == []`、`snapshot.revision={kind:"exclusions",source_run_id}`、复用阶段 `reused_from` 非空、被排除条目不出现在 `answer.json`/`draft.owl`、HermiT 复查通过、交付状态按 `determine_delivery` 重算（含仍为 `pending_review` 的情况）；多冲突场景下新稿重新定位残余冲突并再次排除可收敛
- [x] **T030** [P] `ai-draft/app/test_chain_validate.py`（扩展）：模型路径排除后自动修正尝试恢复同签名公理 → 被过滤；`revision=null`（非确定性模型/复用路径，如语义性规则决策 + 排除）时排除仍生效于最终答案与 OWL；`revision.kind="exclusions"` 缺复用产物 → 显式失败且零模型调用
- [x] **T031** `frontend/src/components/Design/ai-draft/useRunActions.ts`（新增，从 `AiDraft.tsx` 抽出修订/编辑输入/复制摘要/重跑处理）+ `AiDraft.tsx` 接入：`onRevise(decisions, exclusions)` → `createRun` 载荷含 `exclusions`；`AiDraft.tsx` 行数回落到 ≤500；`useRunActions.test.tsx`（新增）覆盖成功/失败/重复提示与本稿切换；现有 AiDraft 关联测试保持通过

**Checkpoint**：排除请求可创建新稿并零模型重编译；旧稿不变；结果如实重算。

---

## Phase 4: User Story 3 - 严格绑定、持久化、继承与旧稿不可变（P1）

**Goal**：服务端只接受父稿真实候选签名；排除记录可追溯并沿父链继承；父稿文件不被改写；非法请求一律拒绝。
**Independent Test**：伪造/过期签名 422 且不建任务；B→C 继承同一签名；父稿文件哈希不变。

- [x] **T032** `core-backend/services/ai_draft_revisions.py`：边界加固（主场逻辑在 T009）——重复签名且内容不同 422、父稿无冲突/无候选或父稿运行中/排队中统一按「未知签名」口径 422（文案 `待排除公理不在当前稿的冲突定位结果中，请重新打开初稿`，不改变 `create_run` 对其它请求的既有行为）、legacy 父稿沿用既有 404/422 文案；所有元数据取服务端记录，客户端多余字段忽略；同一父稿并发提交不同排除各自成立为独立任务
- [x] **T033** [P] `core-backend/tests/test_ai_draft_revisions.py` / `test_ai_draft_bounds.py`（扩展）：422/409 矩阵——未知签名、过期签名、无父稿、父稿不存在 404、新输入组合、原因非法、`other` 无说明、超长说明、超 20 条、重复签名、父稿运行中/排队中（断言文案为「待排除公理不在当前稿的冲突定位结果中，请重新打开初稿」）；断言不产生新任务、不写 request、不触发排队；客户端伪造 `text/locked/sources` 被服务端覆盖
- [x] **T034** [P] `core-backend/tests/test_ai_draft.py`（扩展）：B（排除）→ C（再改确定性规则）继承排除且 `source_run_id` 保留；父稿 `status.json`/`draft.owl`/`report.md` 内容哈希在创建与完成新稿前后不变；`legacy=true` 父稿拒绝
- [x] **T035** [P] `core-backend/tests/test_ai_draft.py`（扩展）：`editable_input` 不返回旧排除（改题不继承）；新输入 + 排除被拒；重新生成（rerun）后排除仍生效于请求记录

**Checkpoint**：服务端边界关闭；继承与不可变有测试保障。

---

## Phase 5: User Story 4 - 排除确认、原因与风险告知（P2）

**Goal**：业务复核内完成选择→原因→确认→生成新稿；锁定/用户确认约束警告；未生效排除纳入底部操作条；既有超限组件抽小并登记门禁。
**Independent Test**：未选原因/`other` 无说明不能提交；取消不发请求；锁定公理弹窗出现警告；确认只发一次并 loading；`ReviewPanel.tsx` ≤500 行。

- [x] **T036** `frontend/src/components/Design/ai-draft/QuestionDetail.tsx`（新增，从 `ReviewPanel.tsx` 抽出逐题审阅卡片与 `AxisTags`）：增加 `question.exclusions` 展示（「人工排除」标签 + 公理文本/原因）；`QuestionDetail.test.tsx`（新增）；`ReviewPanel.tsx` 改为导入；登记进 `vitest.config.ts`
- [x] **T037** `frontend/src/components/Design/ai-draft/RuleReviewSection.tsx`（新增，从 `ReviewPanel.tsx` 抽出规则分组与选择卡片，受控 props 不变）：既有行为逐字保持；`RuleReviewSection.test.tsx`（新增）覆盖分组渲染、选择/取消回调、禁用态与键盘可达；`ReviewPanel.tsx` 改为导入；登记进 `vitest.config.ts`
- [x] **T038** `frontend/src/components/Design/ai-draft/ConflictCard.tsx`（新增）+ `ConflictCard.test.tsx`：展示 `conflict` 候选/组（文本、来源、locked、origin 标签）、单选/多选（原生 checkbox + `aria-label`）、原因下拉（`EXCLUSION_REASONS`）、说明输入（`other` 必填提示）、对 `locked=true` 或 `origin ∈ {user_question, user_confirmed}` 的公理展示醒目警告（文案「该约束来自用户确认/原文强制要求，排除后新稿不再写入」）、`validateExclusionDraft` 提示；已选公理摘要；未定位时显示原因与替代提示；不使用 `any`
- [x] **T039** `frontend/src/components/Design/ai-draft/ReviewPanel.tsx`：接入 `ConflictCard`（数据来自 `snapshot.conflict`，锚点 `id="ai-draft-conflict"`；`target === 'conflict'` 时滚动定位）、合并排除草稿与规则草稿的 dirty/变更摘要/撤销、底部条未生效数量与「复制摘要」禁用提示、生成新稿前的受控 antd `Modal` 确认（列出拟排除公理/原因；对 `locked=true` 或 `origin ∈ {user_question, user_confirmed}` 的公理在弹窗内列出醒目警告文案；`confirmLoading`，取消不提交）；`onRevise(decisions, exclusions)`；**文件 ≤500 行**；`ReviewPanel.test.tsx`（扩展）覆盖勾选/原因校验/取消/确认载荷/loading/失败提示/撤销/dirty 与复制禁用/弹窗警告判据/无障碍（Tab 与 aria）
- [x] **T040** `frontend/src/components/Design/ai-draft/RunView.tsx`：`onRevise` 签名改为 `(decisions: Decision[], exclusions: ExclusionInput[]) => Promise<boolean>`；冲突/排除 dirty 的横幅文案与禁用下载口径复用现有 `rulesDirty`；质量检查 `ConflictSummary` 跳转 `go('review', 'conflict')`；`RunView.test.tsx`（扩展）补 props 与跳转/横幅断言
- [x] **T041** `frontend/src/components/Design/ai-draft/useRunActions.ts` + `AiDraft.tsx`：`handleRevise(decisions, exclusions)` 组装载荷并处理错误提示（422 文案透出 `errorMessage`）、成功后重置 dirty/刷新历史/选中新稿；`handleEditInput`/编辑原问题入口显著提示「已排除的公理不随改题继承，新稿将重新评估全部公理」（不发送 `exclusions`）；`useRunActions.test.tsx` 补排除参数、失败分支、改题不携带排除且提示可见；`AiDraft.tsx` 保持 ≤500 行

**Checkpoint**：真实页面可完成人工排除并生成新稿；交互满足确认与无障碍约束。

---

## Phase 6: User Story 5 - 统一动作与报告未决项同源（P2）

**Goal**：`actions` 成为未决可操作项唯一来源；报告「未决问题与下一步」与诊断分离；前端报告页/复核页消费同一动作；`specification` 建议同源。
**Independent Test**：报告未决行与 `snapshot.actions[].detail` 一一对应；`SPECIFICATION_SUGGESTION` 只定义一次；旧快照无 `actions` 仍正常。

- [x] **T042** `ai-draft/app/actions.py`（新增）：`SPECIFICATION_SUGGESTION` 与 `build_actions({conflict, question_items, checks, error})`：生成 `exclude_axiom`（含未定位降级文案）、逐条 `decide`（`review_pending` 规则，带 `rule_id`）、`edit_question`（`specification_cq` 错误，带 `question_ids`）；字段固定 `action_id/kind/title/detail/rule_id?/signatures?/question_ids?`；`agents.py` 改为从 `actions.py` 导入 `SPECIFICATION_SUGGESTION`（删除本地重复常量）
- [x] **T043** `ai-draft/app/report.py` + `package.py`：`build_actions` 结果写入终态快照 `actions` 与 `provenance.json`；`report.md`「未决问题与下一步」只渲染 actions（`title/detail`），新增「诊断信息」块承载覆盖/测试/可选工具/丢弃公理/修复信息（保留原有信息，不再混入动作建议）；`report.md` 新增「事后修改记录」与「冲突定位」块；`build_report_markdown/build_provenance` 增加 `actions/conflict/exclusions` 参数；失败（`specification`）报告也走 actions 文案；`build_questions` 注入 `exclusions`（按公理来源关联到题）
- [x] **T044** `ai-draft/app/package.py`：计算每条请求排除在新稿的 `applied`（签名命中是否实际滤除；未出现则 `applied=false`）并写入快照 `exclusions`（含 `source_run_id`、原因、说明、元数据）；`question_items` 关联 `exclusions`（`revision` 快照字段已由 T017 输出）
- [x] **T045** [P] `ai-draft/app/test_actions.py`（新增）与 `test_engine.py` 扩展：冲突/规则/specification 三类动作字段与跳转锚点；预算降级时 `exclude_axiom` 动作 detail 含替代路径；报告未决行与 `actions.detail` 逐条相等且无独立第二套建议（grep 断言 `SPECIFICATION_SUGGESTION` 单一定义）；诊断信息块包含原覆盖/测试/丢弃/修复内容；`applied=false` 场景报告与 provenance 一致；冲突定位块仅在存在冲突且 HermiT 冲突码时出现
- [x] **T046** `frontend/src/components/Design/ai-draft/ReportOverview.tsx`：未决区改为渲染 `snapshot.actions`（`decide` 跳转 `review` + `rule_id`；`exclude_axiom`/`edit_question` 跳转对应页/锚点），新增「诊断信息」块与「事后修改记录」表（`snapshot.exclusions`，reason 标签，applied 状态），`revision.kind === 'exclusions'` 时显示确定性修订说明标签（`revision` 仅本组件消费，不改 `RunProgress.tsx`）；`ReportOverview.test.tsx`（扩展）：新快照渲染、旧快照无字段降级为现行展示、跳转回调正确、`revision` 标签只在非空时出现；登记/补齐 `ReportOverview.tsx` 进 `vitest.config.ts`（若原覆盖率不足 80，本任务补齐测试）
- [x] **T047** `frontend/src/components/Design/ai-draft/ReviewPanel.tsx` + `RunView.tsx`：冲突卡片说明与 `exclude_axiom` 动作 detail 同源（`snapshot.actions` 存在时取动作文案，缺失时本地降级）；规则审阅仍按 `questions` 渲染且不重复出现动作摘要；`ReviewPanel.test.tsx`/`RunView.test.tsx` 各补一条同源与降级断言

**Checkpoint**：页面与报告未决项单源；诊断信息不丢失；旧快照可渲染。

---

## Phase 7: User Story 6 - 审计/可追溯与兼容（P3）

**Goal**：报告/溯源快照可追溯排除与定位；旧任务、旧快照、下载白名单、无冲突普通稿全部不回归。
**Independent Test**：新稿下载 zip 的 `report.md`/`provenance.json` 含排除记录；构造无新字段旧快照全组件可渲染；下载白名单测试不变。

- [x] **T048** [P] 引擎测试：`provenance.json` 含 `conflict/exclusions/actions`，排除记录含签名/文本/来源/原因/说明/`source_run_id`/`applied`；`report.md`「事后修改记录」无排除时写「无人工排除」；不出现操作人字段；原自动修正/阶段执行章节不变（扩展 `test_actions.py` 或 `test_engine.py`）
- [x] **T049** [P] `frontend` 测试：`RunView.test.tsx`/`ReviewPanel.test.tsx`/`ReportOverview.test.tsx`/`ConflictSummary.test.tsx` 增加旧快照（无 `conflict/exclusions/actions/revision`、无 `questions[].exclusions`）渲染不报错且行为同现状；`QuestionDetail.test.tsx` 补无排除字段
- [x] **T050** [P] `core-backend/tests/test_ai_draft.py`：旧请求（无 `exclusions`）读取/重跑兼容；`request.exclusions` 缺省为空；下载白名单与交付行为不因新增快照字段变化；`history`/`index` 不含未消费字段
- [x] **T051** `frontend/vitest.config.ts`：登记全部新增/抽出模块（`revision-draft.ts`、`QuestionDetail.tsx`、`RuleReviewSection.tsx`、`ConflictCard.tsx`、`ConflictSummary.tsx`、`useRunActions.ts`、`ReportOverview.tsx`）及其同目录测试（含 `RuleReviewSection.test.tsx`、`QuestionDetail.test.tsx`、`ConflictCard.test.tsx`、`ConflictSummary.test.tsx`、`useRunActions.test.tsx`、`revision-draft.test.ts`）；补齐到阈值 80
- [x] **T052** 文档收尾：`方案.md` 补「事后修改 / 冲突公理定位与人工排除」口径（引用本 spec）；`specs/017-ai-draft/acceptance.md` 追加本次验收条目与未实测项；检查 `plan.md` 结构与本任务产物一致、无未决项
- [x] **T053** [P] 契约核对（章程 VI）：请求字段名与错误文案（plan 契约表）、快照字段（`conflict/exclusions/actions/revision/questions[].exclusions`）、原因码/限额（`contract.py` 与前端 `constants.ts`）、动作 kind、报告章节与 provenance 键与前后端实现逐项一致；确认无未消费字段、无第二套建议文案、无新增端点/阶段/依赖

---

## Phase 8: 收尾验证

- [x] **T054** [P] 引擎全量：`cd ai-draft && pytest app -q`（或仓库既定入口）全绿；新增/修改文件 ≤500 行（存量超限文件仅最小接线，按 plan 偏差登记）
- [x] **T055** [P] core 全量：`cd core-backend && python -m unittest discover -s tests` 全绿；`services/ai_draft.py` ≤500 行、`ai_draft_revisions.py` ≤500 行
- [x] **T056** [P] frontend 全量：`cd frontend && npm run test` 与 `npm run build` 通过；`ReviewPanel.tsx`/`AiDraft.tsx` ≤500 行；新增模块均有同目录测试
- [x] **T057** 契约与验收场景冒烟（**手工或隔离环境**，不联网）：基于仓库内/构造的冲突样本 fixture，注入打桩 HermiT 与打桩模型（或本地离线 HermiT 镜像可用时用真实样本，并在 `acceptance.md` 注明所用环境与差异），走完 冲突定位 → 排除 → 新稿零模型重编译 → 质检/矩阵/业务复核/报告/下载 全链路；记录结果与未实测项
- [x] **T058** [P] 回归确认无外溢：AI 初稿以外的本体/数据库接口/发布等功能未改动（git diff 仅涉及 `ai-draft/`、`core-backend/`、`frontend/`、`specs/017-ai-draft/` 与测试）；容器/nginx 既有配置不被修改
- [x] **T059** 性能实测（章程 V）：core 以 100 次 `parse_exclusions + bind_exclusions` 组合调用统计 P95（基准用例/可复现脚本，目标 <200ms）；frontend 在 jsdom 测试中用 `performance.now()` 测 `ConflictCard` 首渲染耗时（目标 ≤100ms，含 16 条候选的最大样本）与一次选择交互耗时；结果（样本、环境、实测值、是否达标）写入 `specs/017-ai-draft/acceptance.md`「性能实测」小节；超标如实记录原因与后续优化/豁免说明，不修改测试阈值伪造通过

---

## 依赖关系

```text
T001 → T002 → T018
T003 → T007
T004 → T007
T005 → T006；T005 → T007 → T008
T001 → T009 → T010
T011 → T012 → T031/T039/T046
T011 → T013
T011 → T021（core 快照透传/旧快照兼容，不依赖引擎实现）
T005 → T023 → T024 → T025 → T029
T009 → T026 → T027 → T028；T009 → T032 → T033
T015 → T017；T015/T017 → T016；T017 → T019/T020；T019 → T020
T025/T026/T027/T017 → T029；T024/T023 → T030；T025 → T030
T031 → T041
T036/T037 → T039；T038 → T039；T039 → T040 → T041
T042 → T043 → T044 → T045
T042 → T046/T047；T039/T046 → T047
T043/T044 → T048
全部实现 → T049..T059（T059 性能实测在 T054..T056 全绿后执行）
```

**MVP 切分**：Phase 1–4 完成即具备「冲突可定位、可人工排除、新稿确定性重编译复检、持久化继承、非法请求拒绝」的最小可用闭环；Phase 5 补齐真实界面的原因/确认/警告与组件合规；Phase 6 把未决展示与报告收口到同一 `actions`；Phase 7–8 完成审计、兼容与全量回归。
