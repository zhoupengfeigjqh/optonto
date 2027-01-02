# Implementation Plan: 人机定稿 · 阶段分片加载与服务端阶段状态机（第二档）

**Branch**: `018-stage-sharding` | **Date**: 2026-12-31 | **Spec**: [spec.md](./spec.md)

**Input**: 功能规格 `specs/018-stage-sharding/spec.md` + 用户叠加约束：
1. 基于当前前后端技术栈实现（core-backend: Python 3.12 + FastAPI + Pydantic；frontend: Next.js 14 App Router + React 18 + TypeScript + antd 5 + Tailwind；测试 core-backend stdlib unittest/pytest in `tests/`、frontend Vitest co-located）。
2. 高内聚、低耦合；对原有代码与提示词做完整修改或优化。
3. **不做老版兼容**：统一阶段状态模型与阶段分片提示词，不保留旧版全量提示词回退或旧会话只读模式；缺少阶段状态的存量线程在加载时归一为初始阶段状态并落盘。
4. 代码语义统一、准确，前后端与提示词契约完全对齐一致。

## Summary

- **提示词单一来源**：新增 `core-backend/prompts/stages.py` 定义 11 个固定阶段（`StageDefinition`：id/name/unit/goal/entry/exit/focus/片段）与 `build_stage_prompt()`；共享规则片段迁至新增 `core-backend/prompts/shared_rules.py`；`prompts/analysis.py` 只保留稳定前缀（角色目标、全局约束、阶段总览、命名规范、附录参数/返回结构参考格式）、拷问提示词、验证/标题提示词；删除「阶段定稿（强制）单轮」与全部旧全量阶段执行块；系统提示词每轮按「稳定前缀 + 当前阶段片段 + 当前焦点块（阶段/单元/本轮焦点） + 引用/草稿/拷问 + 摘要」拼接（组装由 `services/stage_prompt.py` 统一入口完成）；阶段说明与阶段元数据由同一份定义通过接口下发，前端不硬编码。
- **阶段状态机高内聚**：新增纯函数模块 `services/stage_state.py`（状态构造、归一化、start/advance/modify 迁移、校验不变量、`revision` 乐观并发）与编排模块 `services/stage_flow.py`（在 `thread_store` 写锁内完成读-判-写，业务冲突抛 `errors` 中的 `InvalidInputError`/`ResourceConflictError`）；`services/thread_store.py` 增加公共 `mutate_thread()` 供跨模块在锁内原子修改，禁止路由直连私有符号。
- **服务端权威**：新增 `routers/stage.py` 暴露 `POST /api/threads/{thread_id}/stage`（`action: start|advance|modify`）；`GET /api/threads/{thread_id}` 返回 `stage_state` 与 `stages`（阶段元数据）；`POST /chat` 以服务端 `stage_state` 决定当前阶段并仅在 `intro_shown=true` 时放行；`POST /export` 拆出 `services/thread_export.py`，在同一把写锁内原子完成「校验选中消息→写 md→标记导出→推进阶段状态」，成功后返回 `stage_state` 与 `next_stage`；导出时选中消息必须为未删除、未失效的助手回复，否则 400。
- **前端拆分与对齐**：`ConversationChat.tsx` 收敛为 ≤500 行编排组件（加载/发送/选择/弹窗状态），拆出 `conversation-stage.ts`（纯函数与类型：阶段状态派生、视图锁判定、失效消息判定、下一步文案）、`StageStepper.tsx`、`StageIntroCard.tsx`、`StageNoticeCard.tsx`、`ConversationMessages.tsx`、`ConversationExportModal.tsx`、`ConversationValidateModal.tsx`，各带同目录同名测试并登记 `vitest.config.ts` 覆盖率白名单；交互严格对齐原型与现有能力：阶段说明前置、仅可顺序推进、已完成阶段点击二选一（仅查看/修改并失效后续）、导出成功后弹窗确认进入下一阶段、取消则停留并可点「进入下一阶段」。
- **上下文计量动态化**：`services/context_compactor.py` 的系统提示词 token 估算改为按线程当前阶段动态计算（前缀 + 当前阶段片段 + 拷问 + 目录注入），不再缓存单一全量提示词。

## Technical Context

**Language/Version**: Backend Python 3.12（FastAPI、Pydantic v2、LangChain 流式调用现有封装）；Frontend TypeScript 5 + React 18 + Next.js 14 App Router + antd 5 + Tailwind。

**Primary Dependencies**: 不新增任何第三方依赖。后端沿用 `fastapi`/`pydantic`/现有 LLM 调用与 `fs_store`；前端沿用 `antd`、`react`、现有 SSE `chatStream` 解析与 `@/api/client`。

**Storage**: 线程目录 `.data.json`（经 `services/thread_store.py` + `fs_store` 原子写入，进程级 `RLock` `_write_lock`）；需求文档 `{本体名}_{内容}.md` 写在线程目录，经现有需求文件接口读取。

**Testing**: Backend `core-backend/tests/` 平行测试树（沿用现状：stdlib unittest + pytest 运行），新增端点集成测试覆盖正常/异常/边界；Frontend Vitest + jsdom，新增组件与纯函数同目录 `<模块>.test.ts(x)`，纳入 `frontend/vitest.config.ts` include 白名单并维持 ≥80% 阈值。

**Target Platform**: Web（浏览器对话页「人机定稿」）。

**Project Type**: 前后端分离（现有 `core-backend` + `frontend`），本特性同时改动两侧，契约以 `contracts/http-api.md` 与 `contracts/stage-prompt.md` 为单一来源。

**Performance Goals**: 每轮系统提示词 token 较当前全量约 14,042 降至 ≤6,500（SC-002），仅注入当前阶段片段与当前焦点；阶段状态读写与推进为本地文件操作，P95 <200ms（宪章 V）；前端单次阶段操作本地交互反馈 ≤100ms（宪章 IV）。

**Constraints**:
- 单文件 ≤500 行（宪章 I/II）；`ConversationChat.tsx` 当前 592 行，拆分后编排组件 ≤500 行；后端新增模块均 ≤500 行。
- 前端禁用 `any`；弹窗一律 antd `Modal`，二次确认走现有 `Modal.confirm` 包装范式；表单受控 useState + 手工校验 + `message.warning`。
- 后端严格 routers→services→存储，路由层不得操作文件、不得访问下划线私有符号；业务失败抛 `errors.DomainError` 子类，由全局处理器映射 `{code,message,detail}`。
- 行为返回结构靠名称前缀判定规则冻结不动；2A/2B 命名对齐规则（小驼峰、2A 丢弃源概念保留中文标题）沿用现有共享规则片段，不在本特性改动语义。
- 不改动现有 SSE 协议字段（`status/token/error/done/archived_rounds`），仅扩展阶段相关接口与返回。

**Scale/Scope**: 固定 11 个阶段（阶段0、1A、1B、2A、2B、3、4A、4B、5A、5B、6）；单个线程消息规模数百条；阶段元数据每次随 GET 线程返回，体积固定。

## 规格同步修订（用户指令覆盖）

用户明确要求「不要进行老版兼容」。据此对 `spec.md` 做了以下同步修订（规格现已与本节一致）：
- 「术语」中的旧会话回退模式改为「存量线程统一归一」。
- 「边界情况 9」改为：存量线程缺少阶段状态时加载即归一并落盘，不提供只读旧模式。
- 「用户场景与测试」US4 标题、描述与场景 5 改为统一阶段模型、禁止旧版全量回退，并增加「存量线程加载后即可按统一阶段流程交互」。
- 原「旧会话兼容」章节改为「存量线程归一」；FR-032 改为所有线程统一阶段状态与阶段分片提示词；「关键实体」中的定稿线程说明同步；SC-003 改为统一归一后不再存在双轨行为；假设同步。

本计划后续条款均以修订后的规格为准；原「旧会话兼容」需求不再实现。

## Constitution Check

*GATE: 设计前检查，设计后复核；依据 `.specify/memory/constitution.md` v1.2.0。*

| 原则 | 结论 | 说明 |
|---|---|---|
| I 前端组件化与代码质量 | PASS | 拆分后各文件 ≤500 行；组件 PascalCase、props 与状态显式类型、禁 `any`；纯计算（阶段视图锁、失效判定、下一步文案）下沉到 `conversation-stage.ts`，渲染路径无昂贵计算。 |
| II 后端分层架构与代码质量 | PASS | 路由 `routers/stage.py`、`routers/chat.py`、`routers/threads.py` 只编排与校验入参；阶段迁移与导出编排在 `services/stage_state.py`/`stage_flow.py`/`thread_export.py`；跨模块仅调用 `thread_store.mutate_thread` 等公共接口；新增文件 ≤500 行；无 HTTP 对象进入 service。 |
| III 测试强制覆盖 | PASS | 新增 `test_stage_state.py`（状态机正常/异常/边界）、`test_stage_flow.py`、`test_stage_api.py`（端点集成：start/advance/modify/导出/并发 409）、`test_stage_prompt.py`（分片拼接、占位符、阶段4A 目录注入、旧全量规则缺席）；前端新增 7 个同目录测试与既有 `ConversationChat.test.tsx` 更新；覆盖率 include 白名单登记新模块；LLM 流式与时钟/随机打桩，无占位测试。 |
| IV 无障碍与交互体验 | PASS | 阶段步进器为语义按钮列表，含 `aria-current`、`aria-disabled` 与键盘可达；阶段说明卡与弹窗焦点可见；按钮禁用给出 tooltip 原因；异步操作（加载/进入下一阶段/修改/导出/验证）均有 loading 与成功/失败 `message` 反馈；跳转/回退首屏渲染 ≤100ms。 |
| V 性能标准 | PASS | 提示词按阶段分片，token 预算下降；上下文估算动态化避免缓存旧全量；阶段迁移与导出在单次锁内 O(1) 状态操作，无 N+1；修改后续阶段失效属破坏性操作，有二次确认弹窗（`Modal.confirm` 范式）；外部长耗时 LLM 调用沿用现有超时与流式降级错误回传。 |
| VI 数据一致性与接口契约 | PASS | 阶段状态与消息失效标记在同一写锁内原子更新；`revision` 乐观并发、重复 `advance` 幂等；导出在单锁内先写 md 后标记导出状态，失败不结束阶段；REST 命名沿用 `/api/threads/{thread_id}/...`；错误沿用 `{code,message,detail}`（400/404/409）；契约无只写字段；`contracts/http-api.md` 定义字段并在前后端 TypeScript/Python 类型同步落地；`contracts/stage-prompt.md` 约束提示词两侧（生成与验证）共享片段。 |
| 治理：依赖管控 | PASS | 不新增依赖；无版本变更。 |
| 治理：开发流程 | PASS | 文档全中文；本特性按 spec→plan→（后续）tasks→implement 推进；本计划含 Constitution Check。 |
| 治理：测试组织与命名 | PASS（附经批准偏差） | 前端测试与源文件同目录同名并登记覆盖率 include；后端测试沿用 `core-backend/tests/` 平行树（与章程 2026-10-05 测试共置条款的偏差已按治理程序记录并获维护者批准，见下文「已知偏差与批准记录」）。 |

**设计后复核**：Phase 0/1 设计产物（research/data-model/contracts）未引入新的原则冲突，结论维持全 PASS（含下列经批准偏差）。

## 已知偏差与批准记录

| 项 | 内容 |
|---|---|
| 偏差条款 | 章程「测试组织与命名」：测试文件 MUST 与被测源文件同目录，MUST NOT 另建 `tests/` 平行树 |
| 偏差范围 | 本特性新增的后端测试（`core-backend/tests/test_stage_state.py`、`test_stage_flow.py`、`test_stage_api.py`、`test_stage_prompt.py` 及更新既有后端测试）沿用 `core-backend/tests/` 平行树 |
| 理由 | `core-backend` 现有全部后端测试均位于 `core-backend/tests/` 平行树（stdlib unittest + pytest 运行，测试通过 sys.path 注入导入模块）；单独将新测试放入 `services/`/`routers/` 会导致同一服务两套测试组织与发现/导入机制，增加维护复杂度；治理条款明示不追溯存量代码 |
| 影响面 | 仅后端测试文件位置，不影响生产代码、接口契约与前端测试组织；前端测试仍严格 co-located 且进入覆盖率 include 白名单 |
| 补测期限 | 不适用；若后续统一迁移后端测试树，随迁移一并处理 |
| 批准记录 | 2026-12-31 用户在本轮 `/speckit.analyze` 复核中确认按推荐方案接受该偏差并沿用现状（`core-backend/tests/`） |

## Project Structure

### Documentation (this feature)

```text
specs/018-stage-sharding/
├── spec.md                     # 功能规格（已按“不做老版兼容”修订）
├── plan.md                     # 本文件
├── research.md                 # Phase 0：关键设计决策与取舍
├── data-model.md               # Phase 1：阶段状态/消息/阶段定义数据模型与迁移不变量
├── quickstart.md               # Phase 1：可运行验证指南
├── checklists/requirements.md  # 规格质量清单（已完成）
└── contracts/
    ├── http-api.md             # HTTP 契约（GET 线程、/stage、/chat、/export）
    └── stage-prompt.md         # 阶段分片提示词契约（组成顺序、占位符、共享片段）
```

### Source Code (repository root)

```text
core-backend/
├── prompts/
│   ├── stages.py               # 新增：11 阶段定义 + 提示词片段 + build_stage_prompt
│   ├── shared_rules.py         # 新增：共享规则片段 RULE_* + compose_rules（唯一维护处）
│   ├── analysis.py             # 修改：仅保留稳定前缀/拷问/验证/标题；删除阶段0~6块与阶段定稿轮
│   └── __init__.py             # 修改：导出新符号
├── config.py                   # 修改：重导出列表同步
├── main.py                     # 修改：注册 stage 路由
├── services/
│   ├── stage_state.py          # 新增：阶段状态纯函数与迁移、不变量、revision
│   ├── stage_flow.py           # 新增：阶段动作编排（锁内读-判-写）
│   ├── stage_prompt.py         # 新增：系统提示词组装（前缀+阶段片段+焦点+拷问+目录+引用）
│   ├── thread_export.py        # 新增：导出校验/生成/原子结束阶段
│   ├── thread_store.py         # 修改：新增 mutate_thread；导出文档命名复用
│   └── context_compactor.py    # 修改：系统提示词 token 按当前阶段动态估算
├── routers/
│   ├── stage.py                # 新增：POST /api/threads/{thread_id}/stage
│   ├── chat.py                 # 修改：使用 stage_prompt 与阶段门禁；导出逻辑移出
│   └── threads.py              # 修改：GET 线程返回 stage_state 与 stages
└── tests/
    ├── test_stage_state.py     # 新增
    ├── test_stage_flow.py      # 新增
    ├── test_stage_api.py       # 新增（端点集成）
    ├── test_stage_prompt.py    # 新增
    ├── test_chat_system_prompt.py  # 修改
    ├── test_draft_refs.py      # 修改（系统提示词组装入口变化）
    ├── test_ontology_prompt.py # 修改（共享片段/验证模板仍可用）
    └── test_context_compactor.py # 修改（动态 token 估算）

frontend/src/
├── api/
│   └── threads.ts              # 修改：新增 StageState/StageDefinition/stageAction 类型与接口；export 返回扩展
└── components/Design/
    ├── ConversationChat.tsx          # 修改：编排组件（≤500 行）
    ├── conversation-stage.ts         # 新增：阶段派生纯函数与类型
    ├── conversation-stage.test.ts    # 新增
    ├── StageStepper.tsx              # 新增
    ├── StageStepper.test.tsx         # 新增
    ├── StageIntroCard.tsx            # 新增
    ├── StageIntroCard.test.tsx       # 新增
    ├── StageNoticeCard.tsx           # 新增
    ├── StageNoticeCard.test.tsx      # 新增
    ├── ConversationMessages.tsx      # 新增
    ├── ConversationMessages.test.tsx # 新增
    ├── ConversationExportModal.tsx   # 新增
    ├── ConversationExportModal.test.tsx # 新增
    ├── ConversationValidateModal.tsx # 新增
    ├── ConversationValidateModal.test.tsx # 新增
    └── ConversationChat.test.tsx     # 修改

frontend/vitest.config.ts       # 修改：覆盖率 include 登记新增模块
```

## Phase 0: Outline & Research

已产出 `research.md`，关键决策摘要：
1. **阶段定义单一来源**：阶段元数据与提示词片段同放 `prompts/stages.py`，接口 `stages` 字段直接序列化 `StageDefinition`，前端不复制文案。
2. **提示词结构**：稳定前缀 + 当前阶段片段 + 当前焦点块；删除阶段定稿轮及其引用；拷问模式作为可选附加块；`{common_functions_catalog}` 仅在阶段4A注入。
3. **状态机与并发**：`stage_state` 内嵌 `revision`；迁移函数纯函数返回新状态或抛业务错误；`stage_flow` 在 `thread_store` 写锁内比对 revision 后写入，冲突返回 409。
4. **失效消息与需求文档删除**：`modify` 时直接删除归属后续失效阶段的消息，并依据线程 `stage_exports`（文件→阶段）删除这些阶段导出的需求文档及同名 yaml 分片；目标阶段及之前阶段保留，不依赖阶段名推测。
5. **导出一致性**：导出与「标记阶段结束」合并为一次锁内事务，写文档失败不改变阶段状态；导出仅接受未删除的助手消息，并记录文件名所属阶段。
6. **接口动作**：`/stage` 仅 `start/advance/modify` 三动作；「取消进入下一阶段」只影响前端提示，不产生服务端动作（停留在「已导出未推进」状态，可再点「进入下一阶段」）。
7. **无旧版兼容**：删除 `ANALYSIS_SYSTEM_PROMPT` 全量阶段模式及任何回退分支；存量线程加载时归一为阶段0 初始状态并落盘。
8. **前端拆分边界**：按「纯函数—展示组件—编排组件」拆分，弹窗各自独立以便复用现有 Modal 范式与单测。

## Phase 1: Design & Contracts

- `data-model.md`：`stage_state` 结构、消息字段、阶段定义、迁移表与不变量、归一化规则、并发与幂等。
- `contracts/http-api.md`：GET 线程响应扩展、`POST /stage`、`POST /chat` 门禁、`POST /export` 原子语义与错误码。
- `contracts/stage-prompt.md`：提示词组成顺序、占位符契约、各阶段片段要点、与验证提示词共享片段。
- `quickstart.md`：后端 pytest 与前端 vitest 命令、手工验收路径（阶段说明→推进→回退查看→修改失效→导出→下一阶段→GPT 阶段6 回看）。

## Complexity Tracking

无未批准宪章违规项；唯一偏离章程的测试组织方式（后端测试沿用 `core-backend/tests/` 平行树）已在「已知偏差与批准记录」中登记并获批准。
- `ConversationChat.tsx` 现有 592 行超限，本特性拆分后满足 ≤500 行要求。
