# 数据模型：阶段状态、消息与阶段定义

**Feature**: `018-stage-sharding` | **Date**: 2026-12-31

所有数据随定稿线程 `threads/{thread_id}/.data.json` 持久化（经 `services/thread_store.py` + 原子写 + 进程级写锁）；无新增存储文件。

## 1. 阶段定义（StageDefinition，只读）

来源：`core-backend/prompts/stages.py`（代码内常量，单一定义）。

| 字段 | 类型 | 说明 |
|---|---|---|
| `id` | `string` | 固定阶段编号：`阶段0`、`阶段1A`、`阶段1B`、`阶段2A`、`阶段2B`、`阶段3`、`阶段4A`、`阶段4B`、`阶段5A`、`阶段5B`、`阶段6` |
| `name` | `string` | 短名：领域聚焦、概念清单确认、属性确认、概念关系确认（类级）、对象关系确认（实例级）、行为确认、候选函数清单、函数确认、候选规则清单、规则确认、全局检查与汇总 |
| `unit` | `string` | 单元划分说明（按什么单位讨论） |
| `goal` | `string` | 要做啥（任务目标） |
| `entry` | `string` | 进入条件 |
| `exit` | `string` | 退出条件 |
| `focus` | `string` | 本轮焦点文案（当前焦点块用） |
| `prompt` | `string` | 阶段提示词片段（含原「输出 / 要求」与共享规则占位符），仅后端拼装使用；不随接口下发 |

接口序列化字段（`GET /api/threads/{thread_id}` 的 `stages`）：`id`、`name`、`unit`、`goal`、`entry`、`exit`（不含 `prompt`）。

顺序固定，索引即阶段序号；前端不得自行重排或改动。

## 2. 阶段状态（thread.stage_state）

```json
{
  "current_stage": "阶段0",
  "done_stages": [],
  "invalidated_stages": [],
  "intro_shown": false,
  "exported_current": false,
  "revision": 0
}
```

| 字段 | 类型 | 含义 |
|---|---|---|
| `current_stage` | `string` | 当前阶段 id，必为 11 个阶段之一 |
| `done_stages` | `string[]` | 已完成阶段（有序、去重）；修改回到目标阶段后包含目标阶段自身 |
| `invalidated_stages` | `string[]` | 已失效阶段（有序、去重）；空或恰好为当前阶段之后的连续后缀 |
| `intro_shown` | `bool` | 当前阶段的说明是否已展示（用户是否已点「开始本阶段对话」） |
| `exported_current` | `bool` | 当前阶段是否已导出结束（未推进前的停留态） |
| `revision` | `int` | 阶段状态版本号；每次成功变更 +1，用于乐观并发控制 |

初始状态（新建线程、存量线程归一）：`{current_stage:"阶段0", done_stages:[], invalidated_stages:[], intro_shown:false, exported_current:false, revision:0}`。

### 不变量

1. `current_stage ∈ STAGE_IDS`。
2. `done_stages` 是有序去重子集，包含当前阶段之前的全部阶段，可额外包含 `current_stage` 自身（仅当经 `modify` 回到已完成阶段时）；不包含当前阶段之后的任何阶段。
3. `invalidated_stages` 为空，或等于 `STAGE_IDS[idx(current)+1:]`（当前阶段之后的连续后缀）；与 `done_stages` 无交集。
4. `exported_current == true` ⇒ `intro_shown == true`。
5. `revision` 为非负整数；每次成功迁移 +1；幂等重放不变更。
6. 形态判别：`current_stage ∈ done_stages` 表示当前阶段由 `modify` 回到已完成阶段或（重做中后）再次修改重置；`current_stage ∉ done_stages` 表示初始状态或刚经 `advance` 进入——用于幂等重放判定，不新增存储字段。

## 3. 消息（thread.messages[]）扩展字段

现有消息字段（`id`、`role`、`content`、`timestamp`、`deleted_at?` 等）保持不变，新增：

| 字段 | 类型 | 说明 |
|---|---|---|
| `stage` | `string` | 消息所属阶段 id；创建时写入当前阶段；缺失时（存量数据）归入归一后的 `current_stage` |

规则：
- 只有助手消息可被选中导出/验证；已软删除（`deleted_at` 非空）的助手消息不可选，服务端同样拒绝。
- 消息不再携带 `invalidated`：`modify` 直接删除归属 `later` 阶段的消息；历史残留的已失效消息在加载归一化时丢弃、残留 `invalidated` 字段移除。
- 目标阶段自身消息保留。
- 系统提示消息（若有）按同样规则归属阶段。

## 3.1 导出文档归属（thread.stage_exports）

线程 JSON 以 `stage_exports: Record<string, string>` 记录「导出文件名 → 导出时所属阶段」，供 `modify` 失效时定位并删除需求文档：

- 每次 `/export` 成功（写入或覆盖 `{本体名}_{内容}.md`）时写入 `stage_exports[filename] = 当前阶段`；同名文件被后续阶段重新导出覆盖时归属更新为新阶段。
- `modify` 清理 `stage_exports` 中归属 `later` 阶段的全部条目，并在线程写回成功后删除对应 `.md` 及同名 `.yaml` 分片（`thread_store.delete_stage_doc`）；幂等重放同样执行清理，无残留则不写盘。
- 目标阶段及之前阶段导出的文档保留；`list_requirements` 扫描线程目录 `*.md`，文件被删除后自然不再出现于需求汇总。

## 4. 状态迁移

记 `idx(s)` 为阶段序号，`next(s)` 为紧邻下一阶段（`阶段6` 无）。

### start

- 输入：`{action:"start", revision}`
- 若 `intro_shown == true`：幂等，返回当前状态（200，不变更）。
- 否则 `revision` 必须等于 `stage_state.revision`（不等 → 409 `ResourceConflictError`）。
- 结果：`intro_shown = true`，`revision += 1`。

### advance

- 输入：`{action:"advance", revision, from_stage}`
- 情况 A（正常）：`from_stage == current_stage`
  - `revision` 不等于存储版本 → 409。
  - `intro_shown == false` → 400「请先开始本阶段对话」。
  - `exported_current == false` → 400「当前阶段尚未导出结束，请先完成导出」。
  - `next(current_stage)` 不存在（当前为 `阶段6`）→ 400「已是最终阶段，无下一阶段」。
  - 结果：
    - `done_stages` 追加 `current_stage`（去重并保持阶段顺序）；
    - 若 `next` 在 `invalidated_stages` 中，将其移除；
    - `current_stage = next`；
    - `intro_shown = false`、`exported_current = false`、`revision += 1`；
    - 其他不变量自动保持（`invalidated_stages` 仍为当前之后的连续后缀或空）。
- 情况 B（幂等重放）：`from_stage == prev(current_stage)`，`next(from_stage) == current_stage`，`from_stage ∈ done_stages`，`current_stage ∉ done_stages`（当前阶段是刚经推进进入，而非修改回到的已完成阶段），`intro_shown == false`，`exported_current == false`，且 `current_stage ∉ invalidated_stages` → 200 返回当前状态，不变更、不校验 revision（该请求正是刚刚成功的推进）。
- 其他 `from_stage`（跨阶段、回退、未解锁）→ 版本过期优先 409，否则 400，状态不变。

### modify

- 输入：`{action:"modify", revision, stage}`
- `stage` 必须存在（否则 400）。
- 情况 A（幂等重放）：`stage == current_stage`，`stage ∈ done_stages`，`intro_shown == false`，`exported_current == false`，且 `invalidated_stages == STAGE_IDS[idx(stage)+1:]`（最终阶段时为空列表）。此时仍执行残留清理：删除归属 `later` 的残留消息与 `stage_exports` 条目并删除对应文件（无变化则不写盘），再 200 返回当前状态；不校验 `revision`、不递增。
  - 说明：`current ∉ done_stages` 恒表示当前阶段经 `advance` 进入（或为初始状态），可区分「刚推进进入」与「刚修改回到已完成阶段」两种形态，避免跨动作误判重放。
- 情况 B（正常）：`revision` 必须匹配（否则 409）；目标 `stage` 必须属于已完成范围：`stage ∈ done_stages` 且 `stage ∉ invalidated_stages`（否则 400「只能修改已完成阶段」/「已失效阶段需按顺序重做」）。目标即当前阶段且已在 `done_stages`（重做目标但已开始对话）时同样走正常路径，重置说明与导出标记。
  - 结果：
    - `later = STAGE_IDS[idx(stage)+1:]`；`invalidated_stages = later`（即当前阶段之后的连续后缀；`stage` 为最终阶段时为空列表）；
    - `done_stages = STAGE_IDS[:idx(stage)+1]`（截断至目标含，且补齐目标之前所有阶段，满足不变量 2；`stage` 自身保留在 `done_stages` 中）；
    - `current_stage = stage`；
    - `intro_shown = false`、`exported_current = false`、`revision += 1`；
    - 删除所有 `msg.stage ∈ later` 的消息（聊天区不再显示）；
    - `stage_exports` 中归属 `later` 阶段的条目从线程移除，线程写回成功后删除对应 `.md` 与同名 `.yaml` 分片；
    - 目标阶段自身消息与导出文档保留。
- 目标不存在后续阶段（`stage == 阶段6`）：`later = []`，仅重置说明与导出标记（规格边界）。

### export（由 `/export` 端点触发，非 `/stage` 动作）

- 前置：`revision` 匹配（否则 409）；`intro_shown == true`（否则 400）；`exported_current == false`（否则 400「当前阶段已导出结束」）；无正在进行的对话生成（否则 409）；`selected_indices` 长度恰为 1 且指向存在的、未删除的助手消息（否则 400）；`ontology_name` 非空、`content` 合法（复用 `build_export_doc_name`：非空、非保留名 `data`（不区分大小写）、`本体名_内容` 长度 ≤120、不含 `/` `\`）、线程 `version` 非空（否则 400）。
- 结果：写入 `{本体名}_{内容}.md`（同名覆盖），记录 `stage_exports[filename] = current_stage`，随后 `exported_current = true`、`revision += 1` 并落盘；若线程写回失败则回滚该文件写入。返回 `stage_state` 与 `next_stage`（`next(current_stage)` 或 `null`）。不自动推进（`current_stage`、`done_stages` 不变）。

## 5. 归一化（加载时执行并落盘）

触发点：`thread_store.load_thread` / `get_thread` 读取线程后，以及 `mutate_thread` 锁内读取时。

| 场景 | 归一结果 |
|---|---|
| 无 `stage_state` 字段 | 初始状态（`阶段0`、全空、`intro_shown=false`、`exported_current=false`、`revision=0`） |
| `stage_state` 非对象或 `current_stage` 非合法阶段 id | 初始状态 |
| `done_stages` / `invalidated_stages` 非列表或含非法元素 | 忽略非法元素；去重并按阶段顺序排序；按不变量 2、3 重算（`done_stages` 补齐当前之前的阶段、去除当前之后的阶段；`invalidated_stages` 统一为当前之后的连续后缀或空） |
| `intro_shown` / `exported_current` 非布尔 | `false` |
| `exported_current == true` 但 `intro_shown == false` | `intro_shown = true`（不变量 4） |
| `revision` 非非负整数 | `0` |
| 消息缺 `stage` 或 `stage` 非法 | 归入归一后的 `current_stage` |
| 消息残留 `invalidated == true` | 直接丢弃该消息；其余消息残留 `invalidated` 字段移除 |

归一若产生任何字段变化，立即经存储原子写回；归一不得报错，也不得回退全量提示词模式。

## 6. 并发与幂等

- 并发控制：`revision` 乐观锁；`thread_store.mutate_thread` 写锁串行化进程内并发读写。
- 过期版本（非幂等重放）一律 `ResourceConflictError`（409）`{code:409, message:"线程阶段状态已变化，请刷新后重试", detail:...}`，状态不变。
- 幂等重放（见 §4 start/advance/modify 情况 A/B）：返回 200 当前状态，状态不变（modify 重放同样清理残留的失效阶段消息与导出文档归属）。
- 进程内 `busy` 登记：`/chat` 流式生成期间线程处于忙碌，`/stage` 与 `/export` 返回 409「对话生成中，请稍候重试」；生成结束（成功/失败/取消）在 `finally` 释放。仅内存态，不持久化，重启自清。
- 不同动作基于同一旧版本并发提交：先到者成功并递增版本，后到者版本过期且不满足幂等重放条件 → 409，不发生丢失更新。

## 7. 前端派生状态（瞬态，不持久化）

- `viewingStage: string | null`（仅查看模式，刷新清空）
- `selectedIndex: number | null`（已选助手消息索引，刷新清空；进入查看态、修改生效、导出成功后清空）
- 派生（`conversation-stage.ts`）：
  - 阶段条状态：`invalid`（在 `invalidated_stages`，优先）→ `viewing`（等于 `viewingStage`）→ `current`（等于 `current_stage`）→ `done`（`idx < idx(current)` 或在 `done_stages` 且非无效）→ `locked`（其余）。
  - 输入锁定条件：`viewingStage !== null` 或 `!intro_shown` 或 `exported_current`。
  - 导出/验证可用：存在有效选中（助手消息、未删除、且不在查看态）。
  - 导出按钮额外要求：非查看态、`intro_shown`、`!exported_current`、`!sending`、`!exporting`。
  - 已完成阶段点击：若 `exported_current` 且存在下一阶段 → 提示先进入下一阶段；`invalid` → 提示需按顺序重做；后续未解锁阶段 → 提示不可跳跃；否则弹出「仅查看 / 修改」二选一。
  - 修改确认弹窗：列出 `STAGE_IDS[idx(target)+1:]` 全部阶段名称；确认后调用 `modify`（带 `revision`），成功后清空选中、退出查看态、展示目标阶段说明。
  - 导出成功：`message.success('文档已生成: ' + filename)`、清空选中、以返回的 `stage_state` 更新；`next_stage` 非空弹「是否进入下一阶段」确认（确认调 `advance`；取消留在当前阶段并展示「进入下一阶段」入口），为空弹全流程结束提示。
