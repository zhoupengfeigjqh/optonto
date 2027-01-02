# 提示词契约：阶段分片组装（core-backend）

**Feature**: `018-stage-sharding` | **Date**: 2026-12-31
**落点**：`core-backend/prompts/stages.py`、`core-backend/prompts/shared_rules.py`、`core-backend/prompts/analysis.py`、`core-backend/services/stage_prompt.py`、`core-backend/services/context_compactor.py`。

## 1. 模块职责与符号

| 模块 | 内容 | 说明 |
|---|---|---|
| `prompts/shared_rules.py` | `RULE_OBJECT_DIRECTION`、`RULE_BEHAVIOR_PARAMS`、`RULE_INHERITANCE_CHAIN`、`RULE_CQ_COVERAGE`、`SHARED_RULES`、`compose_rules(text)` | 共享规则片段唯一维护处；公开函数，供 `analysis.py` / `stages.py` / 验证模板使用 |
| `prompts/stages.py` | `StageDefinition`、`STAGES`、`STAGE_IDS`、`get_stage(id)`、`serialize_stage_definitions()`、`build_stage_prompt(id, *, catalog_text=None)` | 11 阶段元数据 + 阶段片段 + 焦点文案；阶段说明与提示词同源 |
| `prompts/analysis.py` | `ANALYSIS_STABLE_PROMPT`、`GRILLING_PROMPT`、`VALIDATION_SYSTEM_PROMPT`、`VALIDATION_PROMPT_TEMPLATE`、`TITLE_SUMMARIZE_PROMPT` | 稳定前缀与验证/标题提示词；**不再包含** `ANALYSIS_SYSTEM_PROMPT`、各阶段全量块、「阶段定稿（强制）单轮」规则 |
| `services/stage_prompt.py` | `build_system_prompt(thread, *, grilling=False, summary_text="", ontology_refs_text="", draft_refs_text="", catalog_text=None)`、`build_focus_block(stage, state)`、`estimate_system_prompt_tokens(stage_state, *, grilling=False, catalog_text=None)` | 系统提示词组装与 token 估算唯一入口；`chat.py` 与 `context_compactor.py` 共同调用 |
| `routers/chat.py` | `_build_system_message(*, stage_state, ...)` 转发 `stage_prompt`；`_langchain_stream` 接收 `stage_state` | 不再直接拼装 `ANALYSIS_SYSTEM_PROMPT` |
| `config.py` / `prompts/__init__.py` | 重导出 `ANALYSIS_STABLE_PROMPT`、`GRILLING_PROMPT`、`VALIDATION_SYSTEM_PROMPT`、`VALIDATION_PROMPT_TEMPLATE`、`TITLE_SUMMARIZE_PROMPT`、`RULE_*` | 删除 `ANALYSIS_SYSTEM_PROMPT` 重导出（无兼容别名） |

## 2. 稳定前缀（ANALYSIS_STABLE_PROMPT）

组成（顺序固定）：
1. `# 角色与核心目标`
2. `# 全局约束`：语义统一、拒绝臆断、一轮一单元、设计原则、描述写作、范围边界、输出格式、AI 建议、业务事实依据。**删除** `## 阶段定稿（强制，贯穿所有阶段）` 整节（含进度行、位置与推进、拷问模式行序、定稿轮强制规则）。
3. `# 阶段总览`（新增）：按 `STAGES` 顺序列出 `id name`，并声明「阶段按固定顺序执行，每轮只处理当前阶段；当前阶段由系统给出，不得自行跳到其他阶段」。
4. `# 命名规范`：保留既有小驼峰、属性命名、2A/2B 关系命名规则（2A 丢弃源概念保留中文标题、行为返回结构前缀判定冻结不动）。
5. `# 附录：参数/返回结构参考格式`。

共享规则占位符（`{RULE_OBJECT_DIRECTION}`、`{RULE_BEHAVIOR_PARAMS}`、`{RULE_INHERITANCE_CHAIN}`、`{RULE_CQ_COVERAGE}`）只在引用它们的阶段片段或验证模板中出现，由 `compose_rules` 统一替换；`ANALYSIS_STABLE_PROMPT` 自身不含未替换占位符。

## 3. 阶段片段（STAGES[i].prompt）

- 由原 `prompts/analysis.py` 的 `## 阶段0` ~ `## 阶段6` 各块迁移而来，保留原「任务目标 / 进入条件 / 单元划分 / 退出条件 / 输出 / 要求」语义；块标题统一为 `## 当前阶段任务：{id} {name}`（用于替代被删除的「执行流程」总标题）。
- 阶段专属规则只存在于本阶段片段中，不得复制到稳定前缀或其他阶段片段（FR-028）。
- 占位符使用：
  - `阶段2B` 片段含 `{RULE_OBJECT_DIRECTION}`。
  - `阶段3` 片段含 `{RULE_BEHAVIOR_PARAMS}`。
  - `阶段4A` 片段含 `{common_functions_catalog}`（**仅此阶段**）；`build_stage_prompt("阶段4A", catalog_text=...)` 注入公共函数目录文本；其他阶段若传入 `catalog_text` 忽略。
  - `阶段6` 片段含 `{RULE_INHERITANCE_CHAIN}` 与 `{RULE_CQ_COVERAGE}`，并在全局检查中显式列出对阶段0~5B 各阶段产出表的核对条目（保留原全量检查口径的引用完整性）。
- 片段内不得残留未替换占位符：`build_stage_prompt` 在返回前校验 `{` 占位符（白名单 `{common_functions_catalog}` 已在阶段4A处理），仍有遗留或 `stage_id` 不存在时抛 `errors.InternalError("阶段定义缺失")`（500），不返回空片段、不回退全量提示词。
- 各阶段 `focus` 文案：一句「本轮聚焦什么」的说明（如 `阶段1B`：「逐个概念定义属性与候选连接键，跨概念同名属性口径清晰」），用于当前焦点块。

### 阶段元数据对照（与原型/原分析提示词同口径）

| id | name | unit | goal 要点 | entry | exit |
|---|---|---|---|---|---|
| 阶段0 | 领域聚焦 | 业务场景与候选 CQ | 梳理业务范围与问题，列出候选 CQ | 新建定稿会话（无前置阶段） | 业务场景与候选 CQ 清单确认并导出 |
| 阶段1A | 概念清单确认 | 全部概念与父子研判 | 确定全部概念并语义统一，研判父子继承 | 阶段0 已确认并导出 | 概念清单总表与父子研判确认并导出 |
| 阶段1B | 属性确认 | 逐概念（属性与候选连接键） | 为概念定义属性并确认候选连接键 | 阶段1A 已确认并导出 | 全部概念属性与候选连接键确认并导出 |
| 阶段2A | 概念关系确认（类级） | 候选概念对 | 确认 SubClassOf / EquivalentClass / DisjointWith | 阶段1B 已确认并导出 | 概念关系全表确认并导出 |
| 阶段2B | 对象关系确认（实例级） | 逐概念对对象关系 | 确认实例间有向边，可导航可推理 | 阶段2A 已确认并导出 | 对象关系全表确认并导出 |
| 阶段3 | 行为确认 | 按概念梳理读写行为 | 确认原子级业务行为与参数 | 阶段2B 已确认并导出 | 行为清单确认并导出 |
| 阶段4A | 候选函数清单 | 候选函数清单 | 基于概念属性与行为梳理候选函数 | 阶段3 已确认并导出 | 候选函数清单确认并导出 |
| 阶段4B | 函数确认 | 逐函数参数与返回 | 逐函数确认输入参数与返回结构 | 阶段4A 已确认并导出 | 全部函数参数与返回结构确认并导出 |
| 阶段5A | 候选规则清单 | 候选规则清单 | 基于行为与函数梳理候选规则 | 阶段4B 已确认并导出 | 候选规则清单确认并导出 |
| 阶段5B | 规则确认 | 逐条规则判定逻辑 | 逐条确认规则判定逻辑 | 阶段5A 已确认并导出 | 全部规则判定逻辑确认并导出 |
| 阶段6 | 全局检查与汇总 | 全局检查项与汇总 | 按约定列名与口径汇总 1A~5B 并全局检查（含 CQ 覆盖） | 阶段5B 已确认并导出 | 全局检查与汇总确认并导出（全流程结束） |

> 上表为契约要点；实现时 `stages.py` 中的 `goal/entry/exit` 文案逐字以原 `prompts/analysis.py` 各阶段「任务目标 / 进入条件 / 退出条件」为准（迁移只搬运不改语义），`__tests__`/`test_stage_prompt.py` 核对与原型 `STAGE_INFO` 一致。
>
> `unit` 为阶段级静态文案（与原型动态单元示例的差异见 `spec.md` 假设），当前焦点块直接引用它；不引入运行期动态单元计算。

## 4. 系统提示词组装顺序

`build_system_prompt` 输出顺序（严格）：

```
[1] ANALYSIS_STABLE_PROMPT
[2] 当前阶段片段（build_stage_prompt(stage_id, catalog_text=...)）
[3] 当前焦点块（build_focus_block）
[4] 存量本体引用 ontology_refs_text（为空则整段不追加）
[5] 草稿引用 draft_refs_text（为空则整段不追加）
[6] GRILLING_PROMPT（grilling=True 时追加）
[7] 历史摘要段（summary_text 非空时追加，沿用现有 _SUMMARY_SECTION 文案）
```

当前焦点块格式（`## 当前焦点` 小节）：

```
## 当前焦点
- 当前阶段：{id} · {name}
- 单元划分：{unit}
- 本轮焦点：{focus}
- 阶段推进：仅处理当前阶段；完成并经用户确认后引导用户导出需求，导出成功即本阶段结束，不得自行进入其他阶段。
- 重做状态：{无 / 本阶段之后的阶段处于失效待重做状态，后续需按顺序逐阶段重做}
```

- `重做状态` 行由 `stage_state.invalidated_stages` 是否非空决定（非空时为后者文案）。
- 当前阶段只来自线程 `stage_state.current_stage`；`chat.py` 忽略客户端传入的任何阶段字段（FR-030）。
- 每轮切换只改变 [2][3]，同一阶段内 [1][2][4][5][6] 稳定，[7] 为可变尾部（前缀缓存友好）。

## 5. 验证 / 标题提示词

- `VALIDATION_PROMPT_TEMPLATE` 继续使用 `compose_rules`，占位符 `{RULE_*}` 来自 `prompts/shared_rules.py`（与阶段片段共用同一份规则文本，FR/SC-003 语义同源）；`{analysis_content}` 由 `/validate` 填入。
- `VALIDATION_SYSTEM_PROMPT`、`TITLE_SUMMARIZE_PROMPT` 内容不变。
- `GRILLING_PROMPT` 删除对 `ANALYSIS_SYSTEM_PROMPT`《推进与状态追踪》及「阶段定稿轮」的引用，改为与阶段模型一致的行序说明（不改变拷问模式的提问纪律），其末尾说明“按当前焦点阶段推进，不得跨阶段”。

## 6. 上下文压缩的 token 估算

`services/context_compactor.py`：
- 删除 `lru_cache` 的 `_system_prompt_tokens()` 固定值；改为 `stage_prompt.estimate_system_prompt_tokens(thread["stage_state"], grilling=...)`（内部按实际组装内容估算：`ANALYSIS_STABLE_PROMPT` + 当前阶段片段（阶段4A 含目录文本）+ 焦点块 + `GRILLING_PROMPT` 常量部分；摘要与引用仍在 `plan_compaction` 中按线程各自计入，避免重复）。
- `plan_compaction(thread)` 的 `system` 项随阶段变化：阶段切换后估算自动更新（FR-031）。
- 测试断言：阶段1B 与阶段4A 的估算值不同、阶段4A 含目录注入、相同阶段估算稳定；典型阶段（阶段1B/阶段4B）组装后的系统提示词（稳定前缀 + 阶段片段 + 焦点）估算 ≤ 6,500 tokens 且相对基线 14,042 tokens 下降 ≥ 50%（SC-001）。

## 7. 对齐核对清单（实现与评审时逐项核对）

- [ ] 阶段 id / name / unit / goal / entry / exit 与原型 `STAGE_INFO`、`STAGES` 一致；实现文案以 `analysis.py` 迁移为准。
- [ ] 只有一份共享规则（`shared_rules.py`），阶段片段与验证模板均引用它。
- [ ] 任何位置不存在 `ANALYSIS_SYSTEM_PROMPT`、阶段定稿轮、旧全量回退分支的引用；`grep` 验证为空。
- [ ] `{common_functions_catalog}` 仅在阶段4A片段出现；其他阶段系统提示词不含目录文本。
- [ ] 阶段片段互斥：阶段 N 的系统提示词不含阶段 M（M≠N）的专属规则标题/关键词（测试以各阶段标志性语句断言）。
- [ ] 阶段定义缺失抛 500 类领域错误，不返回空片段。
