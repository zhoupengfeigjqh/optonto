# 实施计划：AI 初稿 · 事后修改（冲突公理定位、人工排除与统一未决动作）

**Branch**: `017-ai-draft` | **Date**: 2026-12-30 | **Spec**: [spec.md](./spec.md)

**Input**: Feature specification from `specs/017-ai-draft/spec.md`

> 本轮只交付 `spec.md`、`plan.md`、`tasks.md`；实现阶段再补契约核对与执行。研究结论与关键取舍已并入本文件「设计决策」与「契约变更」。

## 摘要

AI 无法也不得删除导致 HermiT `inconsistent / unsatisfiable` 的约束公理。本功能把「看不到冲突原因、只能回滚」补齐为闭环：

1. **冲突定位**（引擎新模块）：仅在发布前必检出现 HermiT 冲突时，对最终答案中的约束条目做有界反事实探测——单条移除后重编译并由 HermiT 复判，列出可解除冲突的单条候选；无单条候选时在预算内求最小冲突集（组）。预算/超时/失败显式降级，不改变原交付结论。
2. **人工排除**（新稿路径）：业务复核中选择候选、填原因、二次确认后创建新稿；排除记录按稳定签名持久化到新请求与快照，后续稿自动继承，服务端严格按父稿 `conflict` 绑定，客户端不能注入任意公理。旧稿不变。
3. **确定性重编译复检**：复用条件成立且本次相对父稿**新增了排除签名**（可同时携带不改上下文的规则决策）时，复用引擎现有 `reused_from` 复用机制与父稿 7 份产物，**零模型调用**（校验阶段禁止自动修正），重编译后完整复检；不满足条件时走现有模型/复用路径（`revision=null`），排除仍按签名过滤。
4. **统一动作**：引擎新增 `actions` 构建器，终态快照输出 `actions`（`decide / edit_question / exclude_axiom`）；报告「未决问题与下一步」与前端未决展示/跳转均只消费这一份结构；不可操作诊断单独列出。
5. **零新增依赖、零新增端点、零新增阶段**：沿用 8 阶段、`POST /runs` 增加可选字段 `exclusions`、现有离线 HermiT 镜像与断网容器。

## 技术上下文

**Language/Version**：Python 3.12（`ai-draft` 引擎、core-backend）；TypeScript 5 + Next.js 14 App Router + React 18 + antd 5（frontend）

**Primary Dependencies**：FastAPI、LangGraph、rdflib、defusedxml、httpx、antd 5、Tailwind（均为现有）。**本功能不新增任何第三方依赖**

**Storage**：任务工作区文件（`ai_draft_workspace` 卷）；core 归档到本体 `ai_drafts/<run_id>/`；请求记录 `request.json` 新增 `exclusions`；不新增表/文件类型（`conflict.json`、`exclusions.json` 为内部工作区文件，不进下载白名单）

**Testing**：引擎 `pytest`（`ai-draft/app/test_*.py`，co-located）；core `unittest`（`core-backend/tests/`，平行树，存量偏差沿用 013/016 口径）；frontend `Vitest + jsdom`（co-located `<模块>.test.ts(x)`，新模块登记 `frontend/vitest.config.ts` include）

**Target Platform**：Linux 容器（docker-compose：core-backend 8001 / ai-draft 8010 内网 / frontend / nginx 81）

**Project Type**：web application（前后端 + 独立引擎/本地校验容器）

**Performance Goals**：
- 前端：冲突卡片/排除选择为本地交互，≤100ms 响应；排除请求沿用现有提交 loading 态。
- 后端：core 解析/绑定为内存校验，P95 <200ms（不含排队与引擎执行）；契约核对与表单读取不引入额外 IO。
- 冲突定位属长耗时外部检查：显式预算（默认 45s）+ 单次探测超时 + 候选上限 16；超限降级为 `complete=false`，不阻塞报告生成。
- 确定性排除修订：零模型调用；耗时仅来自编译与既有本地检查（与普通校验同级）。
- **实施后实测（章程 V 强制，任务 T059）**：core `parse_exclusions + bind_exclusions` 组合连续执行 100 次的 P95 耗时；frontend `ConflictCard` 在 jsdom 中首渲染耗时（`performance.now()`）与选择交互耗时；定位预算/超时用注入时钟在单测中验证；实测结果写入 `specs/017-ai-draft/acceptance.md` 的「性能实测」小节（含样本与口径）。

**Constraints**：
- 仅 HermiT `inconsistent / unsatisfiable` 触发定位；其他失败不触发（FR-001）。
- 不新增阶段键、不新增端点、不新增依赖、不重建 Themis/OOPS 离线镜像（FR/SC-008、假设）。
- 排除不可撤销（同一分支），改题不继承；无用户身份记录。
- 自动修正不得产生/撤销排除；确定性修订严格禁止模型调用。

**Scale/Scope**：单次运行候选约束通常 <20 条（上限 16 探测）；单次请求新增排除 ≤20；报告/前端只多展示一个动作区与一张记录表；涉及引擎 3 个新模块 + 10 个存量文件最小接线（`config/tools/context/main/workflow/agents/axioms/normalizers/package/report`），core 1 个新服务模块 + 4 个存量文件最小接线（`routers/ai_draft.py` 与 `services/ai_draft.py`、`ai_draft_payload.py`、`ai_draft_views.py`），frontend 4 个新组件 + 1 个纯逻辑模块 + 1 个 hook + 既有组件拆分。

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

| 原则 | 落地要求 | 本计划如何满足 |
|---|---|---|
| I. 前端组件化与代码质量 | PascalCase、单文件 ≤500 行、props/状态显式、禁 `any`、渲染路径无昂贵计算 | 新增 `revision-draft.ts`（纯逻辑：选择/校验/变更摘要）、`ConflictCard.tsx`、`ConflictSummary.tsx`、`QuestionDetail.tsx`（从 ReviewPanel 抽出）、`RuleReviewSection.tsx`（从 ReviewPanel 抽出）、`useRunActions.ts`（从 AiDraft 抽出修订/编辑/复制/重跑处理）；`ReviewPanel.tsx` 551 行与 `AiDraft.tsx` 586 行在本次抽出后均回落到 ≤500 行；不改 `RunProgress.tsx`（580 行，质量检查的冲突摘要由 `ConflictSummary` 在 `RunView` 单独渲染）；所有 props/状态显式类型，渲染路径只做数组遍历与查表，不做深拷贝/排序 |
| II. 后端分层与代码质量 | routers→services→repositories；接口层不直连 repositories；业务失败抛 `errors.DomainError`；跨模块不引用 `_` 私有符号；service 不依赖 HTTP；单文件 ≤500 行 | core 新增 `services/ai_draft_revisions.py` 承载 `parse_exclusions / bind_exclusions / merge_inherited / effective_exclusions / prepare_submission`（公开函数、纯逻辑、不依赖 HTTP）；`services/ai_draft.py` 仅调用 `prepare_submission` 并传入既有请求落库逻辑（478→约 485 行，留 ≥15 行余量，实施时以行数门禁验证）；路由仅多读一个表单字段；引擎新逻辑放新文件 `exclusions.py`（签名/枚举/过滤）、`conflicts.py`（有界探测）、`actions.py`（动作与建议文案），存量 `agents.py / axioms.py / normalizers.py / package.py / report.py / tools.py / config.py / context.py / workflow.py / main.py` 只做最小接线调用公开函数；新文件均 <300 行 |
| III. 测试强制覆盖 | 每端点集成测试（正常/异常/边界）、每组件单测、核心覆盖率 ≥80%、外部依赖打桩、新模块登记 include | 引擎：新增 `test_exclusions.py` / `test_conflicts.py` / `test_actions.py`，扩展 `test_engine.py`（端到端零模型排除修订、残留冲突重新定位）、`test_chain_validate.py`（修正不得恢复排除、非确定性路径 `revision=null` 仍过滤）、`test_api.py`、`test_stage_contracts.py`、`test_rules.py`；core：新增 `tests/test_ai_draft_revisions.py`，扩展 `tests/test_ai_draft.py`（`/runs` 集成：绑定/422/409/幂等/继承/rerun/父稿运行中拒收）与 `tests/test_ai_draft_bounds.py`；frontend：新增 `revision-draft.test.ts` / `ConflictCard.test.tsx` / `ConflictSummary.test.tsx` / `QuestionDetail.test.tsx` / `RuleReviewSection.test.tsx` / `useRunActions.test.tsx`，扩展 `ReviewPanel.test.tsx`、`RunView.test.tsx`、`ReportOverview.test.tsx`、`api.test.ts`；新模块全部登记 `vitest.config.ts` include（80 阈值）；HermiT 探测通过注入假探测函数/打桩 `tools.hermit_consistency`，不跑真容器；时间预算用注入时钟验证 |
| IV. 无障碍与交互体验 | 键盘可达、焦点可见、异步三态、不静默等待 | 冲突卡片复选框/原因下拉/说明输入均原生可聚焦控件并带 `aria-label`；确认弹窗用 antd `Modal`（`footer={null}` 只读弹窗规范/确认沿用 `Modal.confirm` 或受控 Modal，按钮带 loading/disabled）；生成新稿三态（idle/请求中/失败提示）；无候选时明确说明原因并可跳转编辑原问题；编辑原问题入口显著提示「已排除的公理不随改题继承，新稿将重新评估全部公理」 |
| V. 性能标准 | 前端首渲染 ≤100ms、后端 P95 <200ms、外部长耗时显式超时与降级、破坏性操作二次确认、禁 N+1、实施后必须产出实测 | 前端本地选择 O(n)，`ConflictCard` 首渲染耗时有测试实测（T059）；core 绑定 O(n) 对候选表查找，P95 由 100 次基准调用实测（T059），结果记入 `acceptance.md`；冲突探测总预算 45s + 每次探测传入剩余超时（复用 `run_offline` timeout），超限降级不阻断；排除是破坏性动作 → 确认弹窗二次确认 + `locked=true` 或 `origin ∈ {user_question, user_confirmed}` 警告；不新增网络/DB 往返 |
| VI. 数据一致性与契约 | 状态变更原子、并发控制、错误统一 `{code,message,detail}`、上游失败不得 2xx 掩盖、契约字段均有消费者、两侧同源同改 | 新稿仍走现有 `publication_lock` + 幂等键 + `request_fingerprint`（纳入有效排除）；父稿只读不改（工作区独立目录）；所有 422 通过 `UnprocessableError`/`ResourceConflictError` 映射统一信封；引擎侧失败（`hermit_consistency` 等）沿用 `kind=error` 不当通过；契约字段清单见下表且每项标注消费者（前端快照展示/报告/下载物）；原因码与限额定义在共享 `ai-draft/contract.py`，前端 `constants.ts` 镜像同一组枚举并写契约测试 |

**偏差登记**（章程要求「不一致 MUST 显式记录并获得批准」，本节即记录）：

| 偏差 | 涉及条款 | 理由 | 影响面 | 整改计划 / 期限 |
|---|---|---|---|---|
| core 新增测试仍在 `core-backend/tests/` 平行树 | 开发工作流「测试组织与命名」co-located 条款 | core-backend 存量全部用例均在 `tests/`，无 co-located discover/覆盖率基建；013/016 已按同口径豁免并获批准 | 测试与被测文件不同目录，按命名映射定位 | 独立 spec 迁移 co-located；本次沿用现状并在本表登记 |
| 存量引擎超限文件仅做最小接线：`axioms.py`（905 行）、`agents.py`（764）、`tools.py`（607）、`contract.py`（640）、`report.py`（512） | II「单文件 ≤500 行」 | 这些文件为存量超限（治理不追溯存量代码）；本次只加导入与调用公开新模块，不趁机重构拆分，避免破坏既有行为与测试基线；`contract.py` 为跨服务唯一契约源，新增原因码/限额必须落在此处 | 文件行数继续高于 500；新逻辑都在 <300 行新模块中 | 新增独立 spec 做引擎模块拆分（把 `agents/axioms/report/tools` 按职责拆包）并补存量测试；本次在评审时由维护者确认豁免 |
| `ReportOverview.tsx`/`RunView.tsx` 等现有前端组件增加少量分支 | I 兼容性 | 仅添加 `actions`/`exclusions`/`conflict` 的条件渲染，不改结构 | 首渲染仍轻量 | 随前端组件拆分计划统一处理 |

**批准记录**：
1. 「core 新增测试仍在 `tests/` 平行树」——沿用 2026-12-13（016）维护者批准口径，本次不再单独决策。
2. 「存量引擎超限文件最小接线」——**待维护者随本计划评审确认**（确认后进入 implement；若不同意，则需先追加引擎拆分 spec）。

**Gate 结论**：I–VI 均有明确落点；两条偏差已登记（第 2 条待确认）。无新增依赖、无新增服务、无新增阶段/端点，可进入 tasks 拆分。

## 项目结构

### 文档（本功能）

```text
specs/017-ai-draft/
├── spec.md              # 本功能规格（新增）
├── plan.md              # 本文件（新增）
├── tasks.md             # 实现任务拆分（新增）
├── acceptance.md        # 既有 AI 初稿验收记录（不改）
├── execution-review.md  # 既有执行逻辑审查（不改）
└── prototype/           # 既有交互原型与静态样式（不改；仅作示意）
```

### 源码（仓库真实布局）

```text
ai-draft/
├── contract.py                               # 修改：EXCLUSION_REASONS / EXCLUSION_REASON_LABELS /
│                                             #       MAX_EXCLUSIONS / MAX_EXCLUSION_NOTE / CONFLICT_* 限额（最小追加）
└── app/
    ├── exclusions.py                         # 新增：signature_of / signature_of_axiom、constraint_entries(answer)、
    │                                         #       constraint_text、exclusion_summary、remove_by_signatures(answer, sigs)（纯函数）
    ├── conflicts.py                          # 新增：locate_conflicts(answer, base_uri, probe, *, budget, limit) 有界诊断
    ├── actions.py                            # 新增：build_actions(...) + SPECIFICATION_SUGGESTION（文案唯一来源）
    ├── config.py                             # 修改：CONFLICT_BUDGET_S（默认 45）、CONFLICT_MAX_PROBES（默认 16）
    ├── tools.py                              # 修改：hermit_consistency(xml, expectations=None, timeout=None)
    │                                         #       （默认行为不变，供探测传剩余预算超时）
    ├── context.py                            # 修改：RunContext 读取 payload.revision / exclusions；持久化字段
    ├── main.py                               # 修改：_execute 将 payload.revision/exclusions 传入；确定性修订前置校验
    ├── workflow.py                           # 修改：validate 在 revision.kind == exclusions 时禁用自动修正
    ├── agents.py                             # 修改：stage_axioms / stage_generate / 修正循环调用排除过滤（最小接线）
    ├── axioms.py                             # 修改：derive_axioms 接受 exclusions，apply_reviews 后应用排除并标记规则 excluded
    ├── normalizers.py                        # 修改：normalize_answer / normalize_correction 之后过滤排除项
    ├── package.py                            # 修改：最终必检后触发定位；写 conflict.json；汇总 exclusions.applied；
    │                                         #       question_items 注入排除标记；组装 actions 传给报告/快照/溯源
    ├── report.py                             # 修改：build_questions 增问题排除摘录；报告增加「事后修改记录」与
    │                                         #       「诊断信息」；「未决问题与下一步」改由 actions 渲染；provenance 增字段
    ├── test_exclusions.py                    # 新增
    ├── test_conflicts.py                     # 新增
    ├── test_actions.py                       # 新增
    ├── test_rules.py                         # 扩展：excluded 规则不计入 review_pending
    ├── test_engine.py                        # 扩展：仅排除修订端到端（零模型、revision、继承、残留冲突重新定位）
    ├── test_chain_validate.py                # 扩展：修正/复用路径不得恢复被排除公理；revision=null 路径仍过滤；
    ├── test_api.py                           # 扩展：引擎快照含 conflict/exclusions/actions/revision
    └── test_stage_contracts.py               # 扩展：阶段仍为 8 个、快照字段形状
core-backend/
├── routers/ai_draft.py                       # 修改：_form_payload JSON/表单分支读取 exclusions
├── services/
│   ├── ai_draft_revisions.py                 # 新增：parse_exclusions / bind_exclusions / merge_inherited
│   │                                         #       / effective_exclusions / prepare_submission（公开、纯逻辑、不依赖 HTTP）
│   ├── ai_draft.py                           # 修改：create_run 调 ai_draft_revisions.prepare_submission 接入排除（父稿/新输入/绑定校验）、
│   │                                         #       _request_fingerprint 纳入排除、rerun 沿用排除、落库 request.exclusions；
│   │                                         #       控制在 ≤500 行（478 + 少量接线，严格逻辑留在 ai_draft_revisions）
│   ├── ai_draft_payload.py                   # 修改：build_payload 传 exclusions；复用兼容且本次新增排除签名非空时设置 revision
│   └── ai_draft_views.py                     # 修改：initial_snapshot 尾部字段默认值（可选）、editable_input 不改
└── tests/
    ├── test_ai_draft_revisions.py            # 新增
    ├── test_ai_draft.py                      # 扩展：/runs 集成（绑定/422/409/幂等/父稿不变/继承/rerun/父稿运行中）
    └── test_ai_draft_bounds.py               # 扩展：边界（上限、超长、伪造）
frontend/src/components/Design/
├── AiDraft.tsx                               # 修改：使用 useRunActions；onRevise 透传排除；dirty 含排除；抽后 ≤500 行
└── ai-draft/
    ├── types.ts                              # 修改：Conflict / Exclusion / Revision / Action / Question.exclusions
    ├── constants.ts                          # 修改：EXCLUSION_REASONS 标签（与 contract.py 同源枚举）
    ├── api.ts                                # 修改：ExclusionInput；ComposeInput.exclusions；buildRunFormData 追加 exclusions
    ├── revision-draft.ts                     # 新增：排除选择状态、校验、载荷、变更摘要、事实性影响摘要
    ├── useRunActions.ts                      # 新增：从 AiDraft 抽出的修订/编辑/复制/重跑处理（含排除提交）
    ├── ConflictCard.tsx                      # 新增：冲突公理选择/原因/说明/锁定警告（业务复核用）
    ├── ConflictSummary.tsx                   # 新增：质量检查只读冲突摘要 + 去处理跳转
    ├── QuestionDetail.tsx                    # 新增：从 ReviewPanel 抽出的逐题审阅卡片（增排除标记）
    ├── RuleReviewSection.tsx                 # 新增：从 ReviewPanel 抽出的规则确认列表
    ├── ReviewPanel.tsx                       # 修改：编排（规则 + 排除 + 确认弹窗 + 底部条 + 矩阵），抽后 ≤500 行
    ├── RunView.tsx                           # 修改：onRevise 签名；质量页渲染 ConflictSummary；review 冲突锚点；横幅文案
    ├── ReportOverview.tsx                    # 修改：actions 未决动作 + 诊断信息 + 事后修改记录表；旧快照降级
    ├── revision-draft.test.ts                # 新增
    ├── ConflictCard.test.tsx                 # 新增
    ├── ConflictSummary.test.tsx              # 新增
    ├── QuestionDetail.test.tsx               # 新增
    ├── RuleReviewSection.test.tsx            # 新增
    ├── useRunActions.test.tsx                # 新增
    ├── api.test.ts                           # 扩展
    ├── ReviewPanel.test.tsx                  # 扩展
    ├── RunView.test.tsx                      # 扩展
    └── ReportOverview.test.tsx               # 扩展
frontend/vitest.config.ts                     # 修改：登记新模块（revision-draft/ConflictCard/ConflictSummary/
                                              #       QuestionDetail/RuleReviewSection/useRunActions/ReportOverview）
```

**Structure Decision**：不新建服务、不新建存储、不新建端点。冲突定位与排除逻辑全部收口到引擎新模块（`exclusions.py` 是签名/过滤的唯一定义，定位、修订过滤、报告与动作都复用它）；core 新增一个服务模块承接请求解析、绑定与提交准备（`prepare_submission`），避免 478 行的 `ai_draft.py` 继续膨胀；前端把既有超限组件先抽小再接入新能力，保证触碰文件回到 500 行以内。

## 设计决策（Phase 0/1 结论，替代独立 research/data-model）

| # | 决策 | 取舍与理由 |
|---|---|---|
| D1 | 冲突定位用「反事实移除 + 重编译 + 现有 HermiT 工具复判」，不改 Themis Java、不加 OWL Explanation 依赖 | 现有 Themis 只返回 `inconsistent/unsatisfiable`；引入 justification 库需改镜像与新增 Java 依赖，违反零新增依赖与离线镜像约束。反事实法用同一判定标准验证候选，可信且可测。 |
| D2 | 候选单位为 `answer.json` 中的约束条目；`signature` 为语义字段规范化哈希 | 答案条目同时是编译器输入，移除即可重编译；不把 `ax-N` 序号当身份（重推导会漂移）；关系条目 required+max 合并为一个单位，避免拆半后语义不明。 |
| D3 | 单条候选优先；无单条候选时用有界删除法求最小冲突集（组） | 单冲突时任一成员单删即可通过，直接列出让用户任选；多冲突时单删无法通过，用 MUS 删除法定位一组相互冲突的公理，用户至少排除组内一条，新稿再定位剩余冲突。 |
| D4 | 探测有界：候选上限 16（独立候选条目，按 `relations → restrictions → subclasses → disjoints → equivalents → subproperties → inverses → characteristics` 固定顺序再按原序截断）、探测次数上限 16（单条与组定位合计）、总预算 45s、每次探测传剩余超时 | 章程 V 要求外部长耗时显式超时与降级；探测结果只作诊断，不参与交付判定，预算耗尽安全降级；固定顺序保证同输入下候选集合稳定可测。 |
| D5 | 排除身份用 `signature`，不用 `axiom_id`；元数据以父稿快照为准 | 服务端绑定父稿 `conflict` 候选；客户端只提交 `{signature, reason, note?}`；模型重抽取签名漂移时如实 `applied=false`。 |
| D6 | 排除只在新稿生效；不撤销；改题不继承；新稿若仍冲突重新定位 | 与现有「旧稿不可变 + 编辑原问题开新血缘」一致；不新增「取消排除」状态机；新稿冲突不复用父稿候选，而是重新走定位，支持多轮逐条排除。 |
| D7 | 「复用条件成立 + 本次相对父稿新增排除签名非空」= 确定性修订：沿用引擎现有 `reused_from` 复用机制 + `revision.kind="exclusions"`；不改上下文的规则决策可同行，仍走确定性路径 | `ai-draft/app` 已有 `reuse` 拷贝 7 份产物、阶段复用跳过模型的路径（`agents.py` 各 stage 的 `ctx.reused_from` 分支）；只需把排除过滤接入 `derive_axioms` / `normalize_answer`，并在 validate 禁用修正，即可保证零模型调用且不另造流程。 |
| D8 | 确定性修订判定放在 core `ai_draft_payload.build_payload`：复用兼容成立且本次相对父请求新增排除签名非空时设置 `revision`；无新增排除（或携带会改变上下文的规则决策导致复用不成立）时 `revision=null` 走既有路径，排除仍过滤 | 复用兼容条件（依赖项、`_review_context`、7 份产物）已在该函数计算一次，单点判定避免 core/引擎各算一套；引擎侧再校验（缺产物/走模型即显式失败）。 |
| D9 | 排除应用在两条路径都生效：`derive_axioms` 后过滤推导公理/规则，`normalize_answer`/修正后过滤答案；修正循环每次追加后再过滤 | 保证模型路径与自动修正都无法恢复被排除公理；规则引用被排除公理时标记 `status="excluded"`，`review_pending` 不再计入。 |
| D10 | 统一动作由引擎 `actions.py` 在终态构建，写入快照并驱动报告 | 报告在引擎内生成，前端只消费快照；把文案生成放同一模块才能做到「同一份 actions」；`SPECIFICATION_SUGGESTION` 迁入 `actions.py`，`agents.py` 引用同一常量。 |
| D11 | 「未决问题与下一步」只渲染 actions；诊断（覆盖/测试/可选工具/丢弃/修复）另立「诊断信息」块 | 保留信息不丢失，同时消除「动作建议」与「报告建议」两套文案；旧归档报告不改写。 |
| D12 | 前端不新增预测预览接口 | 影响预览无确定后端模型（取决于后续全量复检）；界面只展示事实性摘要（已选数量、未选候选、将重新编译并复检、可能仍需继续处理），不承诺结果。 |
| D13 | 确认交互用受控 antd `Modal`（列出公理/原因/警告；确认异步 loading），失败用 `message`；无新库 | 符合前端弹窗与提示范式；破坏性操作二次确认（章程 V）；警告判据为 `locked=true` 或 `origin ∈ {user_question, user_confirmed}`，文案「该约束来自用户确认/原文强制要求，排除后新稿不再写入」。 |
| D14 | 失败与废弃路径：`conflict.json`/`exclusions.json` 仅工作区内部文件，不加入下载白名单；冲突数据随快照/provenance/报告交付 | 不改变既有 `ARTIFACT_FILES`/`ALLOWED_FILE_NAMES` 与下载白名单测试口径。 |

## 契约变更（两侧同源同改）

### 1. 请求：`POST /api/ontologies/{oid}/ai-draft/runs`

新增可选 multipart 字段 `exclusions`（JSON 数组字符串；JSON 提交体兼容同名键）：

```json
[
  { "signature": "3f9c1a7b2d4e6f80", "reason": "business_changed", "note": "业务已取消上限约束" }
]
```

| 校验点 | 错误码/文案（`errors.DomainError` 信封） |
|---|---|
| JSON 非数组/无法解析 | 422 `exclusions 必须是有效 JSON 数组` |
| 项非对象/缺 `signature` 或 `reason` | 422 `exclusions 第 N 项缺少公理签名或排除原因` |
| `reason` 不在 `EXCLUSION_REASONS` | 422 `exclusions 第 N 项排除原因不支持` |
| `note` >500 字符 | 422 `exclusions 第 N 项说明超过 500 字符` |
| `reason == other` 且无 `note` | 422 `排除原因为「其他」时请填写说明` |
| 同一签名重复且内容不同 | 422 `同一公理不能重复排除` |
| 新增条数 >20 | 422 `单次最多排除 20 条公理` |
| 无 `parent_run_id` | 422 `排除公理需基于原稿生成新稿` |
| 同时携带新输入（改题） | 422 `排除公理需基于原稿生成新稿；修改问题后请重新生成` |
| 签名不在父稿 `conflict` 候选/组，且不在父稿已继承排除中 | 422 `待排除公理不在当前稿的冲突定位结果中，请重新打开初稿` |
| 父稿仍在运行/排队（尚未产出可用的 `conflict` 定位结果） | 422 `待排除公理不在当前稿的冲突定位结果中，请重新打开初稿`（按未知签名处理，不改变其他请求的既有行为） |
| 同名幂等键但有效排除不同 | 409（现有 `幂等键已用于其他任务或参数`） |

- 父稿有效排除来自 `parent_request.exclusions`；新任务落库 `request.exclusions = 继承 ∪ 本次新增`（每条含服务端绑定的元数据与 `source_run_id`）。
- `request_fingerprint` 纳入有效排除；`rerun` 沿用 `request.exclusions`；`editable_input` 不返回旧排除（改题不继承），前端编辑原问题入口须提示「已排除的公理不随改题继承，新稿将重新评估全部公理」；legacy 父稿沿用既有 404/422 文案。

### 2. 快照新增字段（`status.json` / `GET /runs/{run_id}` / 归档快照）

| 字段 | 形状 | 消费者 |
|---|---|---|
| `conflict` | `null \| {code, complete, detail, candidates:[{signature, axiom_id, kind, text, sources, locked, origin}], groups:[{group_id, axioms:[同上]}]}` | 质量检查 `ConflictSummary`、业务复核 `ConflictCard`、报告诊断、动作构建 |
| `exclusions` | `[{signature, axiom_id, kind, text, sources, locked, origin, reason, note, applied, source_run_id}]` | 业务复核/报告修改记录表、矩阵标记、溯源、继承绑定 |
| `actions` | `[{action_id, kind, title, detail, rule_id?, signatures?, question_ids?}]` | 报告「未决问题与下一步」、报告页/业务复核未决动作与跳转 |
| `revision` | `null \| {kind: "exclusions", source_run_id}` | 报告页（`ReportOverview`）的确定性修订说明标签、契约核对清单（不改 `RunProgress.tsx`，生成过程页不消费该字段） |
| `questions[].exclusions` | `[{signature, axiom_id, text, reason}]` | 逐题审阅矩阵「人工排除」标签、报告题目行 |

所有字段对旧快照可选；前端与报告生成器均需容错（`undefined` 当作无）。

### 3. 动作类型（`actions[].kind`）

| kind | 触发条件 | 关键字段 | detail 语义 |
|---|---|---|---|
| `exclude_axiom` | `conflict` 非空（含已定位失败降级） | `signatures`（单条候选 + 组内条目） | 说明冲突类型、可用人工排除处理、系统不会替用户选择；未定位时说明原因与替代路径（编辑原问题/重新生成） |
| `decide` | 每条 `review_pending` 规则 | `rule_id` | 待确认规则的标题与问题 |
| `edit_question` | 阻断性 `specification` CQ（`error.code=specification_cq`） | `question_ids` | 与 `SPECIFICATION_SUGGESTION` 同源 |

### 4. 报告与溯源

- `report.md`：新增「## 事后修改记录」（无则写「无人工排除」）；在冲突时新增「## 冲突定位」诊断块；「## 未决问题与下一步」仅渲染 `actions`；新增「## 诊断信息」承载覆盖/测试/可选工具/丢弃/修复等非动作项；失败报告保留「存在 specification 的 CQ（已阻断）」但其建议与 `edit_question` 同源。
- `provenance.json`：新增 `conflict`（摘要或 `null`）、`exclusions`、`actions`；不记录操作人。

### 5. 引擎内部载荷（core → `optonto-ai-draft`，非公网接口）

`build_payload` 既有字段基础上追加：`exclusions`（服务端绑定的有效排除列表）、`revision`（`null | {kind:"exclusions", source_run_id}`）。`_dependencies` 纳入二者以保持恢复一致性。

## 分阶段实施

- **Phase 0/1（本文件已完成）**：冲突定位算法（D1–D4）、排除身份与继承（D5–D6）、确定性修订边界（D7–D8）、应用点（D9）、动作与报告同源（D10–D11）、前端交互与降级（D12–D14）、契约表。
- **Phase 2 Foundational（已完成）**：共享契约常量 → 引擎纯函数模块（签名/枚举/过滤）与配置/工具超时参数 → core 排除解析/绑定模块 → 前端类型/常量/API/纯逻辑。
- **用户故事阶段（已完成）**：见 `tasks.md`（T001–T059 全部勾选），按 US1（定位）→ US2（排除生效与确定性修订）→ US3（绑定/持久化/继承/旧稿不变）→ US4（确认/原因/警告）→ US5（统一动作与报告同源）→ US6（审计/兼容）推进；每个故事含独立测试并可作为增量交付。
- **收尾（已完成）**：全量回归（引擎 pytest 491、core pytest 1040、frontend vitest 979 + build）、契约核对（请求字段/快照字段/动作字段/原因码两侧一致，前端 `constants.test.ts` 自动校验镜像）、性能实测（core 绑定 P95 0.0030ms、`ConflictCard` 首渲染 9.15ms / 交互 4.03ms，写入 `acceptance.md`「性能实测」第 9 节）、文档收尾（`方案.md` 补口径、`acceptance.md` 第 8 节验收记录与未实测项）。

## 复杂度追踪

> 无新增架构复杂度；两条章程偏差（core 测试目录、存量引擎超限文件最小接线）已登记，不构成新的实现复杂度。

| 违规 | 为何需要 | 更简单的替代为何不可行 |
|------|----------|------------------------|
| 无（偏差见「偏差登记」） | — | — |
