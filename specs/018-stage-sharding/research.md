# Phase 0 研究：阶段分片与阶段状态机实现决策

**Feature**: `018-stage-sharding` | **Date**: 2026-12-31

本文件记录实现前的关键技术决策、备选方案与取舍，所有决策均服务于：高内聚低耦合、前后端与提示词语义统一、不做老版兼容。

## D1. 阶段定义单一来源

**决策**：新增 `core-backend/prompts/stages.py`，以 `StageDefinition`（`id`、`name`、`unit`、`goal`、`entry`、`exit`、`prompt`、`focus`）定义 11 个固定阶段，导出 `STAGES`（有序元组）、`STAGE_IDS`、`get_stage(stage_id)`、`serialize_stage_definitions()`、`build_stage_prompt(stage_id, *, catalog_text=None)`。

- `id` 沿用原型与既有提示词标题：`阶段0`、`阶段1A`、`阶段1B`、`阶段2A`、`阶段2B`、`阶段3`、`阶段4A`、`阶段4B`、`阶段5A`、`阶段5B`、`阶段6`。
- `name` 沿用原型短名（领域聚焦 / 概念清单确认 / ...）。
- `goal` / `entry` / `exit` / `unit` 与现有 `prompts/analysis.py` 各阶段「任务目标 / 进入条件 / 退出条件」同口径；`prompt` 为从 `analysis.py` 迁出的阶段专属片段（含原「输出 / 要求」）。

**理由**：阶段说明（前端展示）与阶段提示词片段（模型输入）必须同源，任一阶段调整只改一处（SC-007）。

**备选**：前端维护一份阶段说明常量。否决：会产生双份文案漂移，违反 FR-002。

## D2. 提示词结构：稳定前缀 + 阶段片段 + 当前焦点

**决策**：
- 新增 `core-backend/prompts/shared_rules.py`：承载 `RULE_OBJECT_DIRECTION`、`RULE_BEHAVIOR_PARAMS`、`RULE_INHERITANCE_CHAIN`、`RULE_CQ_COVERAGE`、`SHARED_RULES` 与公共函数 `compose_rules(text)`；`analysis.py`、`stages.py` 均从该模块导入，跨模块不引用下划线私有符号（宪章 II）。
- `prompts/analysis.py` 改为只保留 `ANALYSIS_STABLE_PROMPT`（角色与核心目标、全局约束、阶段总览、命名规范、附录参数/返回结构参考格式）、`GRILLING_PROMPT`、`VALIDATION_SYSTEM_PROMPT`、`VALIDATION_PROMPT_TEMPLATE`、`TITLE_SUMMARIZE_PROMPT`；删除 11 个全量阶段执行块、`## 阶段定稿（强制，贯穿所有阶段）` 整节及其引用、`ANALYSIS_SYSTEM_PROMPT` 符号（不保留兼容别名）。
- 新增 `core-backend/services/stage_prompt.py` 的 `build_system_prompt(thread, *, grilling, summary_text, ontology_refs_text, draft_refs_text, catalog_text)`：按 `稳定前缀 → 阶段片段 → 当前焦点块 → 存量本体引用 → 草稿引用 → 拷问块 → 历史摘要` 拼接。
- `routers/chat.py` 的 `_build_system_message` 只做转发（保持测试可注入 `catalog_text`），`_langchain_stream` 传入线程/阶段信息。
- `services/context_compactor.py` 的 `_system_prompt_tokens` 改为按 `stage_state.current_stage` 动态计算（前缀 + 阶段片段 + 拷问 + 目录注入），去掉 `lru_cache(maxsize=1)` 的固定全量缓存。

**理由**：FR-027/028/029/031、SC-001；阶段定稿轮已由「导出触发阶段结束」取代，保留会与新流程冲突。

**备选**：保留 `ANALYSIS_SYSTEM_PROMPT` 作为缺省回退。否决：用户明确不做老版兼容。

## D3. 阶段状态模型与迁移放在纯函数模块

**决策**：新增 `core-backend/services/stage_state.py`（纯函数，不依赖线程存储与 FastAPI）：
- `initial_state()` → `{current_stage:"阶段0", done_stages:[], invalidated_stages:[], intro_shown:false, exported_current:false, revision:0}`。
- `normalize_thread(thread) -> (normalized_thread, changed)`：补齐/修复 `stage_state`，补齐消息 `stage`，丢弃历史残留失效消息与 `invalidated` 字段，重算不变量，统一在加载时归一（FR-032）。
- `apply_action(state, action, *, stage=None, from_stage=None) -> (new_state, changed)`：实现 `start / advance / modify` 与幂等重放判定，业务不合法抛 `errors.InvalidInputError`，版本过期抛 `errors.ResourceConflictError`。
- `next_stage_of(stage_id) -> str | None`、`stage_index(stage_id)`、`invalidate_later(state, target)` 等辅助。
- `is_stage_completed(state, stage_id)` 等查询函数。

**理由**：状态迁移是核心业务规则，纯函数便于穷举测试；存储与 HTTP 只做编排（宪章 II）。

**备选**：把迁移写进路由或 thread_store。否决：耦合存储与协议，难测并发与不变量。

## D4. 存储层提供受控原子修改入口

**决策**：`services/thread_store.py` 新增公共函数 `mutate_thread(thread_id, mutator)`：在 `_write_lock` 内读取（含归一与加载校验）→ 调 `mutator(thread)`（可抛领域异常，抛则不改不写）→ 写回并返回线程。`stage_flow`、`thread_export` 均经此入口读-判-写，禁止路由直连存储私有符号。

**理由**：锁内事务语义统一，避免散落重复加锁；满足宪章 II 与 FR-010/026。

## D5. 阶段动作接口与幂等/并发判定

**决策**：新增 `routers/stage.py`：`POST /api/threads/{thread_id}/stage`，`action ∈ {start, advance, modify}`，请求体必带 `revision`（客户端观察到的阶段状态版本），`advance` 必带 `from_stage`，`modify` 必带 `stage`。语义如下：

| 动作 | 前置条件 | 结果 | 幂等/并发 |
|---|---|---|---|
| `start` | `intro_shown == false`；否则若 `intro_shown == true` 视为已满足，直接返回当前状态（200，不变更） | `intro_shown = true`，`revision += 1` | 已满足时幂等 200；未满足但版本过期 → 409 |
| `advance` | `from_stage == current_stage`；`intro_shown == true`；`exported_current == true`；存在下一阶段；版本匹配 | 当前阶段记入 `done_stages`；进入紧邻下一阶段；若其在 `invalidated_stages` 中则自动移除；`intro_shown=false`、`exported_current=false`、`revision += 1` | `from_stage` 为当前阶段的紧邻前驱且已成功推进（`current == next(from_stage)`、`from_stage ∈ done_stages`、`current ∉ done_stages`、`intro_shown==false`、`exported_current==false`、`current ∉ invalidated_stages`）→ 幂等 200 返回当前状态；其余过期版本 → 409；非相邻/未导出/说明未展示 → 400 |
| `modify` | 目标 `stage ∈ done_stages` 且 `stage ∉ invalidated_stages`；版本匹配（或满足重放条件） | 目标之后所有阶段进入 `invalidated_stages`；`done_stages` 截断至目标（含）并补齐之前阶段；`current_stage = stage`；`intro_shown=false`、`exported_current=false`、`revision += 1`；把归属到新失效阶段的消息批量标记 `invalidated=true` | 目标已是当前阶段且 `stage ∈ done_stages`、`intro_shown==false`、`exported_current==false`、`invalidated_stages` 已是目标之后后缀 → 幂等 200；其余过期版本 → 409 |

- 「取消进入下一阶段」仅前端行为，不调用服务端；阶段停留在 `exported_current=true` 状态，可再次 `advance`。
- `stage_flow` 返回 `{stage_state, next_stage}`；所有写入经 `thread_store.mutate_thread`。

**理由**：服务端权威、动作最小化（FR-005/009/010/013/014/016）；前端只表达显式意图。

## D6. 失效消息与导出需求文档删除

**决策**：消息仅保留 `stage`（所属阶段，创建时写入，缺省归入当前阶段），不再使用 `invalidated`。`modify` 时直接从线程删除归属到新失效阶段的消息（聊天区不再显示）；导出成功时在线程 `stage_exports` 记录「文件名 → 所属阶段」，`modify` 清理归属失效阶段的条目并删除对应 `.md` 与同名 `.yaml` 分片（需求汇总不再显示）。后续顺序推进进入该阶段只解除阶段级失效，历史残留失效消息在加载归一化时丢弃（FR-015/016）。

**理由**：失效消息与失效阶段导出的需求文档若继续保留，会在聊天区与需求汇总中造成「仍有效」的歧义；直接删除使失效语义无歧义且数据与阶段状态一致。

## D7. 聊天门禁与生成中保护

**决策**：
- `POST /api/threads/{thread_id}/chat` 从线程阶段状态读取当前阶段；`intro_shown == false` 时返回 400（`InvalidInputError`），不落用户消息、不生成回复（FR-030）；前端传入任何阶段字段均忽略。
- 新增 `services/stage_flow.py` 中的进程内 `busy` 登记（`RLock` + `set[thread_id]`）：`/chat` 流式生成开始登记、`finally` 释放；期间 `start/advance/modify/export` 请求返回 409「对话生成中，暂不能切换阶段或导出」。不持久化（单进程后端）。

**理由**：避免半完成对话被阶段切换截断（规格边界「导出中或对话生成中发起阶段切换：拒绝或禁用」）。

## D8. 导出的原子事务

**决策**：新增 `services/thread_export.py`，把现有 `routers/chat.py` 的导出逻辑下沉为 `export_thread(thread_id, *, ontology_name, content, selected_indices, revision)`，在 `thread_store.mutate_thread` 锁内完成：
1. `normalize_thread`；`busy` 检查；`revision` 必须匹配（过期 409）。
2. 校验 `intro_shown == true`、`exported_current == false`（否则 400，提示已结束阶段不可重复导出）。
3. `selected_indices` 必须恰好 1 个（FR-018/021），对应消息存在、为助手角色、未软删除（不额外要求消息属当前阶段，与 FR-018/021 及原型一致）；否则 400。
4. 校验 `ontology_name` 非空、`content` 非空，复用 `thread_store.build_export_doc_name(ontology_name, content)` 的保留名/长度/分隔符校验，校验线程 `version` 非空。
5. 生成 markdown（沿用现有 `# {本体名}·{内容}` / `版本：{version}` / `## {i+1}` 结构），记录旧文件内容快照；经 `thread_store.write_requirement_md` 写入 `{文件名}.md`；随后将 `exported_current=true`、`revision += 1`、`stage_exports[filename]=当前阶段` 写回线程状态。若写回线程失败，恢复旧文件（无旧文件则删除新文件）并抛出原异常，保证「文件生成」与「阶段结束」同成同败（FR-026）。
6. 返回 `{message:"文档已生成", path, filename, stage_state, next_stage}`；不自动推进阶段（FR-024/025）。

**理由**：导出同时是文件写入与阶段状态迁移，必须在同一临界区内完成（FR-023/026、宪章 VI）。

## D9. 存量线程统一归一

**决策**：`thread_store.load_thread` / `get_thread` 读取后调用 `stage_state.normalize_thread`；若发生补齐（缺 `stage_state`、缺消息 `stage`、不变量偏差、残留失效消息），立即写回持久化。归一规则：`stage_state` 缺失或 `current_stage` 非法 → 初始状态；消息缺 `stage` → 当前阶段；消息残留 `invalidated == true` → 丢弃该消息，其余消息移除 `invalidated` 字段；`done_stages`/`invalidated_stages` 去重、按阶段顺序重排并满足 D10 不变量。

**理由**：FR-032 与用户「不做老版兼容」；无分支的第二套模式。

## D10. 阶段状态不变量（迁移后恒成立）

1. `current_stage ∈ STAGE_IDS`。
2. `done_stages` 是无重复的有序子集，且等于「当前阶段之前的所有阶段」加上可选的 `current_stage` 自身（修改回到已完成阶段时保留目标在 `done_stages` 内，便于阶段条与后续截断计算）；当前阶段之后的阶段不在其中。
3. `invalidated_stages` 要么为空，要么恰好等于 `current_stage` 之后所有阶段构成的后缀列表；与 `done_stages` 无交集。
4. `exported_current == true` 蕴含 `intro_shown == true`。
5. `revision` 为非负整数，每次成功变更 +1；归一后不减少持久值（初始化为 0 时除外）。

## D11. 前端拆分与类型对齐

**决策**：
- `frontend/src/api/threads.ts` 新增 `StageState`、`StageDefinition`、`StageAction`、`StageActionResult` 类型；`Thread` 增加 `stage_state: StageState`、`stages: StageDefinition[]`；新增 `stageAction(threadId, payload)`；`exportThread` 增加 `revision` 参数、返回增加 `stage_state` 与 `next_stage`；`validateAnalysis` 继续接收 `selected_indices`（服务端增加已删除/越界消息校验）。
- `ConversationChat.tsx`（现状 592 行）收敛为编排组件（≤500 行）：加载/刷新、发送、选中、弹窗开关、阶段动作调用、SSE 处理；派生逻辑与子组件拆分：
  - `conversation-stage.ts`：纯函数 `stageIndex`、`nextStageOf`、`stageStatusOf(stage, state, viewingStage)`（返回 `current|done|viewing|invalid|locked`）、`isInputLocked`、`canExport`、`canValidate`、`canToggleSelect`、`laterStages`、`findStage`。
  - `StageStepper.tsx`：11 阶段按钮条（`aria-current`、`aria-disabled`、键盘可达、禁用原因 title），点击回调交由编排组件处理。
  - `StageIntroCard.tsx`：阶段说明（goal/entry/unit/exit）+「开始本阶段对话」按钮 + loading。
  - `StageNoticeCard.tsx`：查看态卡片（返回当前阶段 / 修改本阶段）、已导出待推进卡片（进入下一阶段）、全流程结束卡片。
  - `ConversationMessages.tsx`：消息列表、阶段标签、助手消息 ○ 单选按钮（删除/查看态禁用）。
  - `ConversationExportModal.tsx`：导出弹窗（本体名/内容/版本、校验、确认 loading）。
  - `ConversationValidateModal.tsx`：验证结果弹窗。
- 各新模块与 `ConversationChat.test.tsx` 同目录同名测试；全部登记 `frontend/vitest.config.ts` 的 include 白名单。

**理由**：宪章 I（≤500 行、组件化、禁 `any`）；弹窗与交互沿用现有 antd `Modal` + `message` 范式。

## D12. 测试与验证策略

- 后端（沿用 `core-backend/tests/` 平行树，存量偏差）：
  - `test_stage_state.py`：初始状态、各动作正常/非法/边界、不变量、重放幂等、409 冲突、归一化（缺状态/缺消息阶段/非法阶段）。
  - `test_stage_flow.py`：经临时线程目录验证锁内迁移、修改删除后续阶段消息与导出文档（含同名 yaml）、推进解除阶段失效、generation busy 冲突、导出原子性与失败回滚（打桩写文件抛错）。
  - `test_stage_api.py`：FastAPI 集成验证 GET 线程含 `stage_state`/`stages`、`/stage` 各动作 200/400/409、`/chat` 说明未展示 400、`/export` 成功返回扩展字段与选中校验（空/多个/已删除/保留名 data/超长）、失败不改阶段状态。
  - `test_stage_prompt.py`：系统提示词组成顺序、阶段互斥（阶段1B 不含阶段2A 专属规则）、阶段4A 目录注入仅该阶段、阶段6 保留共享规则引用、阶段定义缺失抛 500 类错误、token 估算随阶段变化。
  - 更新既有 `test_chat_system_prompt.py`、`test_draft_refs.py`、`test_ontology_prompt.py`、`test_context_compactor.py`。
- 前端（Vitest + jsdom，co-located）：纯函数穷举阶段状态派生；组件测试覆盖禁用原因、查看态、修改确认、导出校验、弹窗交互；`ConversationChat.test.tsx` 覆盖从加载阶段说明→开始→发送 SSE→选中→导出→进入下一阶段→回退修改失效的关键链路；mock 全部网络请求，无真实 LLM。
