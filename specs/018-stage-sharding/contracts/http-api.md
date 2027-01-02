# HTTP 契约：阶段状态机与阶段分片（core-backend）

**Feature**: `018-stage-sharding` | **Date**: 2026-12-31
**对齐方**：`frontend/src/api/threads.ts` 类型与调用、`core-backend/routers/{threads,stage,chat}.py`、`core-backend/services/{stage_state,stage_flow,stage_prompt,thread_export,thread_store,context_compactor}.py`。

所有端点沿用现有前缀 `/api/threads`，错误沿用全局统一格式（`errors.DomainError` 映射）：

```json
{ "code": 400, "message": "当前阶段尚未导出结束，请先完成导出", "detail": "当前阶段尚未导出结束，请先完成导出" }
```

| 状态码 | 错误类 | 典型场景 |
|---|---|---|
| 400 | `InvalidInputError` | 跳跃/回退/未解锁推进；说明未展示时推进或对话；未导出推进；非法目标阶段；导出校验失败；选中消息不存在或已删除/多条/为空；阶段定义缺失时的业务拒绝（定义缺失本身为 500） |
| 404 | `NotFoundError` | 线程不存在（沿用现有） |
| 409 | `ResourceConflictError` | `revision` 过期且非幂等重放；对话生成中发起阶段动作或导出 |
| 422 | 参数校验（FastAPI 折叠） | 请求体缺少必填字段或类型错误 |
| 500 | `InternalError` | 阶段 id 存在但阶段定义/片段缺失（FR 边界：明确报错，不得空片段或回退全量） |

JSON 均使用 UTF-8；字段名一律 `snake_case`，与 Python 层一致；前端 TypeScript 侧按同名映射。

---

## 1. `GET /api/threads/{thread_id}`（扩展响应）

沿用现有查询参数 `scenario`、`ontology`、归属校验、消息列表等全部字段，新增：

| 新增字段 | 类型 | 说明 |
|---|---|---|
| `stage_state` | `StageState` | 服务端归一后的阶段状态（见下） |
| `stages` | `StageDefinition[]` | 11 个阶段元数据，顺序固定；由 `prompts/stages.py` 序列化 |

```json
{
  "id": "t_xxx",
  "title": "人机定稿",
  "status": "active",
  "version": "v1",
  "ontology_name": "订单排程",
  "messages": [
    { "id": "m1", "role": "user", "content": "……", "timestamp": "…", "stage": "阶段0" }
  ],
  "stage_state": {
    "current_stage": "阶段0",
    "done_stages": [],
    "invalidated_stages": [],
    "intro_shown": false,
    "exported_current": false,
    "revision": 0
  },
  "stages": [
    {
      "id": "阶段0",
      "name": "领域聚焦",
      "unit": "业务场景与候选 CQ",
      "goal": "把业务范围和业务问题梳理清楚，并列出候选能力问题（CQ）。",
      "entry": "新建定稿会话（无前置阶段）",
      "exit": "业务场景与候选 CQ 清单经用户确认，并导出需求"
    }
  ]
}
```

约束：
- 每次 GET 都返回 11 项 `stages`，前端不硬编码阶段文案；`stages[i].id` 的顺序即阶段顺序。
- 对缺少 `stage_state` 的存量线程：响应前完成归一、落盘，并返回归一后的状态与消息字段。
- 其他端点（`POST ""` 创建线程、`PUT /{id}`、`DELETE`、`DELETE /messages/{message_id}`、`POST /clear`、需求文件端点）响应结构不变；创建线程时初始化初始 `stage_state`。

---

## 2. `POST /api/threads/{thread_id}/stage`（新增）

用途：显式阶段动作——开始本阶段对话、顺序推进、修改已完成阶段（使后续失效）。

请求体：

```json
{
  "action": "start | advance | modify",
  "revision": 0,
  "from_stage": "阶段1B",
  "stage": "阶段0"
}
```

| 字段 | 必填 | 类型 | 说明 |
|---|---|---|---|
| `action` | 是 | `"start" \| "advance" \| "modify"` | 动作；其他值 → 422 |
| `revision` | 是 | `int >= 0` | 客户端观察到的 `stage_state.revision` |
| `from_stage` | `advance` 必填 | `string` | 客户端认为的当前阶段；用于幂等重放识别 |
| `stage` | `modify` 必填 | `string` | 目标已完成阶段 id |

响应（200）：

```json
{
  "stage_state": {
    "current_stage": "阶段2A",
    "done_stages": ["阶段0", "阶段1A", "阶段1B"],
    "invalidated_stages": [],
    "intro_shown": false,
    "exported_current": false,
    "revision": 4
  },
  "next_stage": "阶段2B"
}
```

`next_stage` 为 `stage_state.current_stage` 的紧邻下一阶段 id；当前为 `阶段6` 时为 `null`。

各动作语义与错误（与 `data-model.md` §4 完全一致）：

### 2.1 `start`

- `intro_shown == true`：幂等 200，返回当前 `stage_state`。
- `revision` 过期：409「线程阶段状态已变化，请刷新后重试」。
- 成功：`intro_shown=true`、`revision += 1`。

### 2.2 `advance`

- 正常（`from_stage == current_stage`）：
  - `revision` 过期 → 409。
  - `intro_shown == false` → 400「请先开始本阶段对话」。
  - `exported_current == false` → 400「当前阶段尚未导出结束，请先完成导出」。
  - `current_stage == "阶段6"` → 400「已是最终阶段，无下一阶段」。
  - 成功：`done_stages` 追加当前阶段；进入紧邻下一阶段，若其在 `invalidated_stages` 中则移除；`intro_shown=false`、`exported_current=false`、`revision += 1`。
- 幂等重放（`from_stage` 为当前阶段紧邻前驱，且已成功推进：`from_stage ∈ done_stages`、`current_stage ∉ done_stages`、`intro_shown == false`、`exported_current == false`、`current_stage ∉ invalidated_stages`）：200 返回当前 `stage_state`，不变更、不校验 `revision`。
- 其余（跳阶段、回退、`from_stage` 非当前且非紧邻前驱）：`revision` 过期 → 409；否则 400「只能按顺序逐阶段推进，不能跳跃或回退」。

### 2.3 `modify`

- 目标 `stage` 必须为合法阶段 id（否则 400「目标阶段不存在」）。
- 幂等重放（`stage == current_stage`、`stage ∈ done_stages`、`intro_shown == false`、`exported_current == false`、`invalidated_stages == 目标之后所有阶段`（最终阶段为空列表））：清理残留的目标之后阶段消息/导出文档归属（有变化才写盘），200 返回当前状态。
- 正常：
  - `revision` 过期 → 409。
  - 目标不合法：在 `invalidated_stages` 中 → 400「已失效阶段需按顺序重做」；`stage ∉ done_stages` → 400「只能修改已完成阶段」。
  - 成功：`invalidated_stages = 目标之后所有阶段`；`done_stages = STAGE_IDS[:目标序号+1]`（截断至目标含并补齐之前阶段）；`current_stage = stage`；`intro_shown=false`、`exported_current=false`、`revision += 1`；删除归属新失效阶段的消息、移除 `stage_exports` 中归属新失效阶段的条目并随线程原子落盘，落盘成功后删除对应 `.md` 与同名 `.yaml` 分片（目标阶段及之前阶段消息/文档保留）。目标即当前阶段且已在 `done_stages`（重做中已重新开始对话后再次修改当前阶段，见 `spec.md` 边界情况）同样走本路径。

说明：
- 「取消进入下一阶段」无服务端端点；前端停留在 `exported_current=true` 状态，用户之后再次调用 `advance`。
- 阶段动作与 `/chat` 流式生成冲突：生成中返回 409「对话生成中，请稍候重试」。

---

## 3. `POST /api/threads/{thread_id}/chat`（门禁变化，SSE 协议不变）

请求体不变：`{ "message": "…", "grilling": false }`（前端传入的多余阶段字段一律忽略）。

新增门禁（在追加消息与生成之前判定）：
- 线程处于忙碌（生成中）→ 409「对话生成中，请稍候重试」。
- `stage_state.intro_shown == false` → 400「请先点击「开始本阶段对话」」。
- 当前阶段取自服务端归一后的 `stage_state.current_stage`，不采用任何客户端传值；系统提示词按该阶段组装（见 `contracts/stage-prompt.md`）。

成功路径：
- 追加的用户消息与助手占位消息携带 `stage = current_stage`。
- SSE 事件字段保持现有 `status / token / error / done / archived_rounds`，不新增阶段字段；前端在流结束后按现有 `refreshThread()` 获取最新阶段状态与消息。
- 若阶段定义缺失导致提示词无法组装：生成前抛 `InternalError`（500「阶段定义缺失」），不落用户消息、不发 SSE 错误事件伪装成功（与现有 LLM 异常以 SSE `error` 事件下发区分：配置缺失是请求前置失败，返回 HTTP 错误）。

---

## 4. `POST /api/threads/{thread_id}/export`（请求与响应扩展）

请求体：

```json
{
  "ontology_name": "订单排程",
  "content": "行为",
  "selected_indices": [3],
  "revision": 7
}
```

| 字段 | 必填 | 类型 | 说明 |
|---|---|---|---|
| `ontology_name` | 是 | `string` | 本体名，非空；用于文档名与正文标题 |
| `content` | 是 | `string` | 需求内容，必填；禁止保留名 `data`（不区分大小写）；`本体名_内容` ≤120 字符；不含 `/` `\` |
| `selected_indices` | 是 | `int[]` | 必须恰好 1 项，指向存在的、未删除的助手消息（按线程消息数组下标） |
| `revision` | 是 | `int >= 0` | 客户端观察到的 `stage_state.revision` |

校验顺序与错误（全部 400，除过期版本 409 与生成中 409）：
1. 线程忙碌 → 409。
2. `revision` 不等于存储版本 → 409。
3. `intro_shown == false` → 400「请先开始本阶段对话」。
4. `exported_current == true` → 400「当前阶段已导出结束，请进入下一阶段」。
5. `selected_indices` 长度不为 1 → 400「请先选中一条助手回复」。
6. 下标越界/消息已删除/非助手角色 → 400「所选内容不可导出」。
7. `ontology_name` 为空或 `content` 为空 → 400；复用 `build_export_doc_name` 校验：保留名 `data` → 400「内容不能使用保留名 data（与线程元数据冲突）」；路径分隔符 → 400「本体名或内容包含非法字符」；长度 >120 → 400「本体名+内容过长（超过120字符）」。
8. 线程 `version` 为空 → 400「版本不能为空」。

成功响应（200）：

```json
{
  "message": "文档已生成",
  "path": "需求汇总/订单排程_行为.md",
  "filename": "订单排程_行为.md",
  "stage_state": {
    "current_stage": "阶段1B",
    "done_stages": ["阶段0", "阶段1A"],
    "invalidated_stages": [],
    "intro_shown": true,
    "exported_current": true,
    "revision": 8
  },
  "next_stage": "阶段2A"
}
```

行为契约：
- 文档正文沿用现有生成规则（`# {本体名}·{内容}`、`版本：{version}`、所选消息按 `## {i+1}` 分节），写入 `{本体名}_{内容}.md`（同名覆盖），沿用现有 `write_requirement_md` 与 `mark_documented` 的记录方式；同时在 `thread.stage_exports` 记录 `{filename: current_stage}`，供 `modify` 失效时删除对应需求文档与同名 yaml 分片。
- 文件写入与 `exported_current = true`、`revision += 1` 在同一线程写锁临界区内完成，整体成功才返回 200；文件写入或线程写回失败时回滚文件变更、阶段状态保持未结束，返回错误（FR-026）。
- 不自动推进阶段：`current_stage`、`done_stages` 不变；前端依据 `next_stage` 弹窗询问是否进入下一阶段。
- 导出成功后任何再次导出（`exported_current == true`）均 400，直至 `advance` 或 `modify` 重置。

---

## 5. `POST /api/threads/{thread_id}/validate`（校验增强）

请求体不变：`{ "selected_indices": [3] }`。
新增校验：所选下标对应消息必须存在、未软删除且为助手角色，否则 400「所选消息不存在或已删除」；其余逻辑（`VALIDATION_PROMPT_TEMPLATE` + `VALIDATION_SYSTEM_PROMPT`，写入 `validate_result`）不变。验证不依赖阶段状态与 `intro_shown`（沿用 FR-019）。

---

## 6. 前后端类型映射（单一来源核对清单）

| 后端（Python dict/响应） | 前端（`frontend/src/api/threads.ts`） |
|---|---|
| `stage_state.current_stage` | `StageState.current_stage: string` |
| `stage_state.done_stages` | `StageState.done_stages: string[]` |
| `stage_state.invalidated_stages` | `StageState.invalidated_stages: string[]` |
| `stage_state.intro_shown` | `StageState.intro_shown: boolean` |
| `stage_state.exported_current` | `StageState.exported_current: boolean` |
| `stage_state.revision` | `StageState.revision: number` |
| `stages[].{id,name,unit,goal,entry,exit}` | `StageDefinition.{id,name,unit,goal,entry,exit}: string` |
| `POST /stage` → `{stage_state, next_stage}` | `stageAction(threadId, payload): Promise<StageActionResult>` |
| `POST /export` → `{message, path, filename, stage_state, next_stage}` | `exportThread(...): Promise<{message:string; path:string; filename:string; stage_state:StageState; next_stage:string | null}>` |
| 消息 `stage` | `ThreadMessage.stage?: string` |
