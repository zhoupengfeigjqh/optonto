# Feature Specification: 本体技能确定性渲染（无模板）

**Feature Branch**: `014-ontology-skill-render`

**Created**: 2026-12-10

**Updated**: 2026-12-20（输出契约由四节修订为三节）

**Status**: Implemented

**Input**: User description:

> 2026-12-10：skill 输出改为纯函数确定性渲染：直接结合本体文件把 SKILL.md 构建出来，不走模板与模型。
>
> 2026-12-20：技能只输出三部分——① 本体概念（中文、英文、描述）；② 本体概念属性（中文、英文、类型、约束）；
> ③ 本体对象关系（概念（左）--关系名（基数）--概念（右））。不输出行为、函数、规则。

---

## 背景与动机

SKILL.md 走「纯函数渲染」而非「模板 + LLM 抄写」，输出里没有需要"撰写"的内容，全部是本体数据的机械搬运：

| 章节 | 唯一数据来源 |
|---|---|
| 1 本体概念 | `concepts[]`（title / name / description） |
| 2 本体概念属性 | `concepts[]` 的有效属性（`services.inheritance.effective_map`）：`attribute.title` / `name` / `type` / `constraint` |
| 3 本体对象关系 | `object_relations[]`（source / target / name / title / cardinality），**不含行为列** |

2026-12-20 修订后，行为、函数、规则不再进入技能正文：技能只描述本体的静态语义模型
（概念、属性、对象关系），执行契约由 MCP 工具与服务侧承载。

继续交给 LLM 抄写只会引入四类风险：漏字段、改类型、编造行为/关系、同一输入两次输出不一致；
而且没配置 `LLM_API_KEY` 时生成直接 400。因此生成保持为**纯函数渲染**。

## 术语与边界（Terms & Boundaries）

本 spec 反复出现的"确定性渲染 / 硬编码"，在所有章节中**统一按以下定义理解**，不得作他用：

- **格式常量硬编码**：SKILL.md 的**结构**由代码常量决定——三个章节标题与顺序、概念表 3 个列头、
  属性表 4 个列头、对象关系表 3 个列头、关系列的 `名称（中文名）·基数` 形状、
  分隔符（`、`、`；`）、缺失值占位（`-`）、章末统计行与自动简介句式。这些**必须写死在代码里**，是契约的一部分。
- **业务内容数据驱动**：概念、属性、关系的**全部展示字段值**（名称、中文标题、描述、类型、约束、基数……）
  在每次生成时从 `ontology.yaml`（经 `OntologyData` 归一）现读。**禁止**把任何本体的具体内容写进代码，
  **禁止**在代码里准备"某个本体"的默认值或特例兜底；数据结构缺失时只能落成占位符 `-`，不能落成某个具体业务值。
- **有效属性口径（2026-12-20）**：第 2 节的属性取**有效属性**=
  `services.inheritance.effective_map(data.concepts)` 的结果（自有属性 ∪ 继承属性，继承收窄已合成）；
  约束文本复用 `services.ontology_summary.format_constraint`（唯一实现），无约束落 `-`。
- **不输出的内容**：
  - 行为、函数、规则（定义与关联关系全部不输出，正文不得出现"行为""函数""规则"章节）；
  - 对象关系中的行为列（不再以行为-概念-关系-概念-行为五元组输出）；
  - 概念关系 `concept_relations`（`SubClassOf` / `EquivalentClass` / `DisjointWith`）不输出；
  - 行为/函数的 `params` / `response`（由 MCP 工具的 `inputSchema`/`outputSchema` 承载）；
  - "关系体系的逻辑说明""重要业务流程"等归纳性叙述段落（2026-12-10 已明确否决三种替代方案）。
- **零模型调用**：生成链路上不得出现任何 LLM 调用（提示词、`llm_text`、API Key 依赖），
  不得以"模型不可用则降级"的方式保留模型分支。

## User Scenarios & Testing *(mandatory)*

### User Story 1 - 一键生成本体技能（三节结构、数据零漂移）(Priority: P1)

管理员在「本体 → 技能」中点生成，填技能英文名（与可选简介），系统立刻按本体文件渲染出 SKILL.md：
第一节是本体概念表，第二节是各概念的有效属性表，第三节是对象关系表（不含行为）。生成结果与本体数据逐字段一致，
不需要任何模型调用。

**Why this priority**：这是本期的全部用户价值。生成结果不准，技能对智能体就是误导；三节结构即交付物本体。

**Independent Test**：以 `生产调度/原材料采购和库存` 本体生成技能，核对：6 个概念、14 个属性、7 条对象关系
在文中全部出现；抽查任意属性约束与 `ontology.yaml` 一致；正文不含行为/函数/规则章节；全体 `|` 与换行已转义。

**Acceptance Scenarios**：

1. **Given** 一个本体，**When** 调用生成，**Then** 输出只含
   `## 1 本体概念` ~ `## 3 本体对象关系` 三节，无第四、第五节，也不含行为/函数/规则章节。
2. **Given** 任意概念，**When** 渲染概念表行，**Then** 该行严格为 `中文名 | 英文名 | 描述`，缺值落 `-`。
3. **Given** 某概念有有效属性（含继承），**When** 渲染属性表，**Then** 该概念标题下输出
   `中文名 | 英文名 | 类型 | 约束` 四列表格；无属性概念标题下正文落 `-`。
4. **Given** 任意对象关系 `source→target`，**When** 渲染关系表行，**Then** 该行严格为
   `概念（左） | 关系名（中文名）·基数 | 概念（右）`，方向不反转，无行为列。
5. **Given** 同一本体连续生成两次，**Then** 两次输出**逐字节相同**。
6. **Given** 环境未配置 `LLM_API_KEY`，**When** 生成，**Then** 仍然成功（不再有 400「未配置 LLM API Key」）。
7. **Given** 请求体传了「技能简介」，**Then** 该文案写入 frontmatter `description`；未传则由数据推导一句
   `《场景》/《本体》本体技能：N 个概念、M 个属性、K 条对象关系`。
8. **Given** 生成成功，**Then** frontmatter 仍由服务端注入 `metadata` 四元组（ontology_id/ontology_name/
   scenario_id/scenario_name），与现状一致。

---

### User Story 2 - 生成结果可回归、可断言 (Priority: P1)

工程师改渲染逻辑后，不需要人工比对长文：结构性断言（章节数、表格列数、条目数、字段是否齐全）
与整篇快照一起跑，任何漂移在 CI 里直接失败。

**Independent Test**：`tests/test_skill_render.py` 对固定本体的渲染结果做结构断言；
删掉任意一个概念/属性/关系后条目数断言必须变红，往正文加回行为章节时"不得出现"断言必须变红。

**Acceptance Scenarios**：

1. **Given** 渲染器输出，**When** 统计二级标题，**Then** 恰好 3 个且顺序固定。
2. **Given** 概念表，**When** 按 `|` 切分数据行，**Then** 每行恒为 3 个单元格（含转义后）。
3. **Given** 属性表，**When** 按 `|` 切分数据行，**Then** 每行恒为 4 个单元格（含转义后）。
4. **Given** 对象关系表，**When** 按 `|` 切分数据行，**Then** 每行恒为 3 个单元格（含转义后）。
5. **Given** 任意本体，**Then** 正文**不含**行为/函数/规则章节，也不含 `json` 代码块。
6. **Given** 本体无任何概念/关系，**Then** 三节仍存在，各节正文写 `-`（结构恒定，便于外部解析）。

---

### User Story 3 - 既有技能管理链路不退化 (Priority: P2)

技能列表、查看、编辑、保存、下载、删除的行为与现在一致：前端仍拿到 `{message, skill_name, content}`，
保存时仍注入 `metadata`，手工编辑后 `format_ok` 判定规则不变。

**Why this priority**：生成只是链路的一环，接口形状变化会连带前端与既有契约用例失效。

**Independent Test**：调用生成 → 查看内容 → 改简介保存 → 列表 `description` 同步变化；
`test_skills_contract.py` 全绿（不修改既有断言）。

**Acceptance Scenarios**：

1. **Given** 生成成功，**When** 前端打开查看，**Then** 正文按 Markdown 渲染，表格正常。
2. **Given** 管理员修改「技能简介」，**Then** 只改 frontmatter `description`，正文逐字不变。
3. **Given** `skill_name` 含大写/空格/非法字符，**Then** 仍按既有规则 400（校验逻辑不下沉到渲染器）。
4. **Given** 本体不存在，**Then** 仍 404（既有 `get_ontology_names` 行为）。

---

### User Story 4 - 退役模板与模型依赖 (Priority: P3)

模板文件、技能生成提示词、配置导出、只为喂模型而存在的摘要器、以及"防 LLM 说废话"的校验函数一并下线，
仓库里不留无人消费的技能生成资产。

**Independent Test**：全仓 grep `skill_template` / `SKILL_GENERATE` / `read_skill_template` /
`validate_generated_skill` / `ontology_summary.build` 均无引用；core 测试全绿。

---

### Edge Cases

- **概念无描述 / 中文名缺失**：概念表对应单元格写 `-`。
- **概念无有效属性**：该概念标题仍输出，属性正文写 `-`。
- **继承属性**：按 `effective_map` 合入子概念（含收窄后的 enum / 范围 / pattern），不标注继承来源；
  继承环/悬空父概念按 `effective_map` 既有容错截断，不抛错。
- **属性无约束**：约束列写 `-`。
- **关系引用不存在的概念**：概念单元格按名字原样输出并附 `（-）` 作为标题，不报错、不静默丢弃该关系。
- **关系无中文名**：关系列输出 `名称·基数`；基数缺失按 `ObjectRelationItem` 默认值 `1:N`。
- **标题/描述/约束含 `|`、`\n`**：表格单元格内 `|` 转义为 `\|`、换行替换为空格。
- **本体是空壳**（无概念/关系）：三节仍输出，各节正文写 `-` 并在章末统计行写 0。
- **同名技能重复生成**：覆盖写（既有 `write_skill_md` 语义），不产生副本。
- **同名并发生成**：以最后写入者为准（与现状一致，本期不引入锁）。

## Requirements *(mandatory)*

### 输出结构（唯一契约，2026-12-20）

```text
---
name: <skill_name>
description: <入参简介，或自动推导的一句>
---

# <本体名称>本体技能

## 1 本体概念
| 中文名 | 英文名 | 描述 |
|---|---|---|
<每个概念一行>

## 2 本体概念属性
### <概念英文名>（<概念中文名>）
| 中文名 | 英文名 | 类型 | 约束 |
|---|---|---|---|
<该概念每条有效属性一行；无属性时本行写 ->

## 3 本体对象关系
| 概念（左） | 关系 | 概念（右） |
|---|---|---|
| <概念（左）> | <关系名（中文名）·基数> | <概念（右）> |
<关系为空时本行写 ->

共 <C> 个概念、<A> 个属性、<R> 条对象关系。
```

### Functional Requirements

- **FR-001**：生成端点 MUST NOT 调用 `llm_text`，MUST NOT 读取模板文件；渲染全程为纯函数。
- **FR-002**：输出 MUST 恰好包含 3 个二级业务章节，标题与顺序固定为
  `## 1 本体概念`、`## 2 本体概念属性`、`## 3 本体对象关系`；
  MUST NOT 输出行为、函数、规则章节，MUST NOT 输出"重要业务流程""本体基本信息"等额外章节。
- **FR-003**：第 1 节 MUST 覆盖全部 `concepts[]`，三列固定为「中文名、英文名、描述」，字段原样取自
  `title` / `name` / `description`，空值写 `-`。
- **FR-004**：第 2 节 MUST 覆盖全部 `concepts[]`（按概念分组），每组
  属性取 `services.inheritance.effective_map(data.concepts)` 的有效属性；四列固定为「中文名、英文名、类型、约束」；
  约束文本 MUST 复用 `services.ontology_summary.format_constraint`；无属性概念标题下写 `-`。
- **FR-005**：第 3 节 MUST 覆盖全部 `object_relations[]`，三列固定为「概念（左）、关系、概念（右）」；
  关系列格式 `关系名（中文名）·基数`，方向恒为 `source → target`；MUST NOT 出现行为列，MUST NOT 编造行为。
- **FR-006**：MUST NOT 输出 `concept_relations`、`behaviors`、`functions`、`rules`；
  MUST NOT 出现 `params` / `response`、JSON 代码块或"输入参数""输出结构"字样。
- **FR-007**：章末统计行与自动简介 MUST 使用 `concepts / attributes / object_relations` 三个计数，
  不得再出现行为/函数/规则计数；`attributes` 为各概念有效属性数之和。
- **FR-008**：所有字段 MUST 原样取自本体数据，不增删、不改写、不翻译专有名词。
- **FR-009**：正文 MUST NOT 出现 JSON 代码块；frontmatter 的 `description` 含冒号/引号/换行时，
  MUST 写成 YAML 双引号标量（`json.dumps(..., ensure_ascii=False)` 形式），保证回读一致。
- **FR-010**：条目顺序 MUST 等于本体 YAML 中的列表顺序（概念、属性、关系均不排序）。
- **FR-011**：表格渲染 MUST 转义 `|`（`\|`）并把换行替换为空格，避免破坏列数。
- **FR-012**：同一本体 + 同一 `skill_name` + 同一 `description` 的两次渲染结果 MUST 逐字节相同。
- **FR-013**：REST 契约 MUST 保持不变：`POST /api/ontologies/{ontology_id}/skills/{skill_name}/generate`，
  请求体 `{description}`，响应 `{message, skill_name, content}`，`skill_name` 校验规则不变。
- **FR-014**：生成 MUST 在未配置 `LLM_API_KEY` 时可用；不得恢复"未配置 Key → 400"的分支。
- **FR-015**：`metadata` 四元组 MUST 仍由 `skill_store.stamp_metadata` 在落盘前注入，渲染器只负责
  `name` / `description` 与正文。
- **FR-016**：退役资产 MUST 保持删除且全仓无引用：`skill_template.md`、`prompts/skill_generate.py`、
  `SKILL_GENERATE_*`、`skill_store.read_skill_template`/`SKILL_TEMPLATE_PATH`/
  `validate_generated_skill`、`ontology_summary.build`（保留 `format_constraint`）。
- **FR-017**：前端生成弹窗文案 MUST 描述三节正文（本体概念、概念属性、对象关系），不得暗示模型生成或四节旧结构。

### Key Entities

- **OntologyData（只读输入）**：`concepts[]`、`object_relations[]`、`behaviors[]`、`functions[]`、`rules[]`；
  渲染只消费 `concepts` 与 `object_relations`（含 `concepts[].sub_class_of` / `attribute_restrictions`
  以合成有效属性），不读 `behaviors`、`functions`、`rules`、`concept_relations`、`securities`。
- **渲染上下文**：`skill_name`（英文、由路径参数提供）、`description`（可空）、`ontology_name`、
  `scenario_name`（仅用于自动简介与标题）。
- **SKILL.md（输出）**：frontmatter（name/description/metadata）+ 三节正文。

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**：生成耗时 ≤ 50ms（纯内存渲染，不含磁盘写入）。
- **SC-002**：对 `原材料采购和库存` 本体，6 概念 / 14 属性 / 7 对象关系在输出中的覆盖率 **100%**。
- **SC-003**：同一输入连续渲染 100 次，输出哈希 **1 个**（完全一致）。
- **SC-004**：未配置 `LLM_API_KEY` 时生成成功率 **100%**。
- **SC-005**：`test_skill_render.py` 覆盖结构断言（章节数=3、概念表 3 列、属性表 4 列、关系表 3 列）、
  继承属性合并、空值分支、转义分支与幂等；全部通过。
- **SC-006**：全仓 grep 五个退役符号均为 0 命中；core 测试套件全绿。

## Assumptions

- 技能只服务"给外部智能体读懂本体静态语义"这一用途，因此只输出概念、属性、对象关系；
  行为/函数/规则与执行契约归 MCP 工具层，不重复写入技能。
- 属性采用有效属性（含继承与收窄），与运行面 MCP / `ontology_refs` 口径一致。
- 对象关系保留关系中文名，格式 `name（title）·cardinality`，便于阅读与跨节对应。
- `ontology.yaml` 是唯一事实源，渲染不读 `data_engines.yaml`、`securities.yaml`。
- 既有 SKILL.md（旧四节）由用户重新生成或手工迁移，本期不做批量改写。

## Out of Scope

- 不输出行为、函数、规则、概念关系（`concept_relations`）或任何叙述段落。
- 不输出 `params` / `response`。
- 不改技能存储结构（仍是 `<scenario>/<ontology>/skills/<skill>/SKILL.md`）。
- 不改前端列表/编辑/保存/下载接口。
- 不引入 Markdown 渲染库或模板引擎（纯字符串拼接）。
