# Feature Specification: 本体技能确定性渲染（无模板）

**Feature Branch**: `014-ontology-skill-render`

**Created**: 2026-12-10

**Status**: Draft

**Input**: User description:

> skill 输出只包含四块：① 本体关系网络，五元组形式（行为-概念-关系-概念-行为）；② 本体行为的定义与关联概念；
> ③ 本体函数的定义与关联概念；④ 本体规则的定义与关联函数。
> 不用技能模板：直接结合本体文件把 SKILL.md 构建出来，spec / plan / tasks 单独成一个任务。

---

## 背景与动机

当前 SKILL.md 走「`.data/templates/skill_template.md` + LLM 抄写」：`routers/skills.py:112-155` 读模板、
把 `services/ontology_summary.build` 的摘要塞进提示词，调 `llm_text` 生成全文，再清洗对话残留、校验 frontmatter。

改为四节结构后，**输出里不再有任何需要"撰写"的内容**——四节全部是本体数据的机械搬运：

| 章节 | 唯一数据来源 |
|---|---|
| 1 关系网络 | `relations[]`（source/target/cardinality/title）× `behaviors[].concept` |
| 2 行为 | `behaviors[]`（name/title/concept/op_type/description；params/response **不输出**） |
| 3 函数 | `functions[]`（name/title/type/related_concepts/description；params/response **不输出**） |
| 4 规则 | `rules[]`（name/title/position/behavior/related_functions/data_supplements/rule_design） |

继续交给 LLM 抄写只会引入四类风险：漏字段、改类型、编造行为/关系、同一输入两次输出不一致；
而且没配置 `LLM_API_KEY` 时生成直接 400（`routers/skills.py:131-132`）。因此本期把生成改为**纯函数渲染**。

## 术语与边界（Terms & Boundaries）

本 spec 反复出现的"确定性渲染 / 硬编码"，在所有章节中**统一按以下定义理解**，不得作他用：

- **格式常量硬编码**：SKILL.md 的**结构**由代码常量决定——四个章节标题与顺序、五元组 5 个列头、
  关系的 `名称（标题）·基数` 形状、字段标签（`**所属概念**：` 等）、分隔符（`；`、`、`）、
  缺失值占位（`-`）、空对象占位（`{}`）、固定说明句（如"直接调用同名 MCP 工具 `<name>`"）、
  章末统计行与自动简介句式。这些**必须写死在代码里**，是契约的一部分。
- **业务内容数据驱动**：概念、关系、行为、函数、规则的**全部展示字段值**（名称、中文标题、描述、
  `related_concepts`、`position`、通过/不通过文案……）在每次生成时从 `ontology.yaml` 现读。
  **禁止**把任何本体的具体内容写进代码，**禁止**在代码里准备"某个本体"的默认值或特例兜底；
  数据结构缺失时只能落成占位符 `-`，不能落成某个具体业务值。
- **不输出的字段**：行为与函数的 `params` / `response`（输入参数、输出结构）**不出现在技能正文里**
  （2026-12-10 追加口径）。它们属于工具调用契约，由 MCP 工具的 `inputSchema`/`outputSchema` 承载。
- **零模型调用**：生成链路上不得出现任何 LLM 调用（提示词、`llm_text`、API Key 依赖），
  不得以"模型不可用则降级"的方式保留模型分支。

**明确不产出的内容**（2026-12-10 决策，三种替代方案一并否决）：

| 不产出 | 原因 | 已否决的替代方案 |
|---|---|---|
| "关系体系的逻辑说明"段落 | 归纳性叙述，对任意本体无法硬编码出正确答案 | ① 生成后由人补写；② 只对这一小段保留 LLM；③ 用度数/统计启发式生成 |
| "重要业务流程"段落 | 同上，且会暗示执行顺序，容易误导智能体 | 同上 |

技能正文只做"数据的结构化搬运"，不做解释、不做推断、不给建议。

## User Scenarios & Testing *(mandatory)*

### User Story 1 - 一键生成本体技能（四节结构、数据零漂移）(Priority: P1)

管理员在「本体 → 技能」中点生成，填技能英文名（与可选简介），系统立刻按本体文件渲染出 SKILL.md：
第一节是关系网络五元组表，第二/三/四节分别是行为、函数、规则的定义。生成结果与本体数据逐字段一致，
不需要任何模型调用。

**Why this priority**：这是本期的全部用户价值。生成结果不准，技能对智能体就是误导；四节结构即交付物本体。

**Independent Test**：以 `生产调度/原材料采购和库存` 本体生成 `raw-material-inventory`，核对：6 个概念、
5 条关系、8 个行为、6 个函数、4 条规则在文中全部出现；抽查 1 条规则的通过/不通过文案与
`ontology.yaml` 逐字相同；正文不含"输入参数/输出结构"小节；全体 `\|` 与换行已转义，表格列数恒为 5。

**Acceptance Scenarios**：

1. **Given** 一个含 6 概念 / 5 关系 / 8 行为 / 6 函数 / 4 规则的本体，**When** 调用生成，**Then** 输出只含
   `## 1 本体关系网络（五元组）`~`## 4 本体规则定义（关联函数）` 四节，无第五个业务章节。
2. **Given** 任意关系 `source→target`，**When** 渲染五元组行，**Then** 该行严格为
   `行为(左) | 概念(左) | 关系名（中文标题）·基数 | 概念(右) | 行为(右)`，方向不反转。
3. **Given** 概念 `CustomerOrder` 没有任何行为，**When** 渲染其所在关系，**Then** 左端行为列输出 `-`，
   不得凭空生成一个行为名。
4. **Given** 某概念上挂多个行为（如 `PurchaseRecord`：`CreatePurchaseRecord`/`CancelPurchaseRecord`/
   `ReceiveRawMaterial`/`QueryPurchaseRecords`），**When** 渲染，**Then** 这些行为按本体中的先后顺序以「；」连接。
5. **Given** 同一本体连续生成两次，**Then** 两次输出**逐字节相同**。
6. **Given** 环境未配置 `LLM_API_KEY`，**When** 生成，**Then** 仍然成功（不再有 400「未配置 LLM API Key」）。
7. **Given** 请求体传了「技能简介」，**Then** 该文案写入 frontmatter `description`；未传则由数据推导一句
   `《场景》/《本体》本体技能：N 条概念关系、M 个行为、K 个函数、R 条规则`。
8. **Given** 生成成功，**Then** frontmatter 仍由服务端注入 `metadata` 四元组（ontology_id/ontology_name/
   scenario_id/scenario_name），与现状一致。

---

### User Story 2 - 生成结果可回归、可断言 (Priority: P1)

工程师改渲染逻辑后，不需要人工比对长文：结构性断言（章节数、五元组列数、条目数、字段是否齐全）
与整篇快照一起跑，任何漂移在 CI 里直接失败。

**Why this priority**：确定性渲染的价值一半在"可测"。没有断言，等于把 LLM 的不可控换成了静默的错渲染。

**Independent Test**：新增 `tests/test_skill_render.py`，对固定本体的渲染结果做结构断言 + 快照比较；
删掉任意一条规则后条目数断言必须变红，把 `输入参数` 小节加回正文时"不得出现"断言必须变红。

**Acceptance Scenarios**：

1. **Given** 渲染器输出，**When** 统计二级标题，**Then** 恰好 4 个且顺序固定。
2. **Given** 五元组表，**When** 按 `|` 切分数据行，**Then** 每行恒为 5 个单元格（含转义后）。
3. **Given** 本体有 8 行为 / 6 函数 / 4 规则，**When** 渲染，**Then** 二级章节内的三级标题数分别为 8 / 6 / 4。
4. **Given** 任意行为或函数，**Then** 正文**不含**"输入参数""输出结构"小节，也不含 `json` 代码块。
5. **Given** 本体无任何规则，**Then** 第 4 节仍存在，正文写 `-`（结构恒定，便于外部解析）。

---

### User Story 3 - 既有技能管理链路不退化 (Priority: P2)

技能列表、查看、编辑、保存、下载、删除的行为与现在一致：前端仍拿到 `{message, skill_name, content}`，
保存时仍注入 `metadata`，手工编辑后 `format_ok` 判定规则不变。

**Why this priority**：生成只是链路的一环，接口形状变化会连带前端与既有 5 个用例失效。

**Independent Test**：调用生成 → 查看内容 → 改简介保存 → 列表 `description` 同步变化；
`test_skills_contract.py` 全绿（不修改既有断言）。

**Acceptance Scenarios**：

1. **Given** 生成成功，**When** 前端打开查看，**Then** 正文按 Markdown 渲染，表格与代码块正常。
2. **Given** 管理员修改「技能简介」，**Then** 只改 frontmatter `description`，正文逐字不变。
3. **Given** `skill_name` 含大写/空格/非法字符，**Then** 仍按既有规则 400（校验逻辑不下沉到渲染器）。
4. **Given** 本体不存在，**Then** 仍 404（既有 `get_ontology_names` 行为）。

---

### User Story 4 - 退役模板与模型依赖 (Priority: P3)

模板文件、技能生成提示词、配置导出、只为喂模型而存在的摘要器、以及"防 LLM 说废话"的校验函数一并下线，
仓库里不留无人消费的技能生成资产。

**Why this priority**：清理不产生新价值，但不清理就留下两套真相（模板 vs 渲染器），后续必然漂移。

**Independent Test**：全仓 grep `skill_template` / `SKILL_GENERATE` / `read_skill_template` /
`validate_generated_skill` / `ontology_summary.build` 均无引用；core 测试全绿。

**Acceptance Scenarios**：

1. **Given** 清理完成，**Then** `.data/templates/skill_template.md`、`core-backend/prompts/skill_generate.py` 删除。
2. **Given** 清理完成，**Then** `services/ontology_summary.py` 仍保留 `format_constraint`
   （被 `services/ontology_refs.py` 复用），仅删除只为 LLM 摘要服务的 `build` 及相关常量。
3. **Given** 清理完成，**Then** `routers/skills.py` 的生成端点内不再出现 `llm_text` / prompt / 对话残留清洗。

---

### Edge Cases

- **概念无行为**：`CustomerOrder` → 五元组行为列 `-`（不是空串、不是"无"）。
- **行为 `concept` 为空**：该行为不出现在五元组任何一端，但必须出现在第 2 节（所属概念写 `-`）。
- **关系引用不存在的概念**：概念单元格按名字原样输出并附 `-` 作为标题，不报错、不静默丢弃该关系。
- **规则无 `related_functions` / 无 `rule_design`**：关联函数写 `-`；判定与提示写 `-`。
- **函数 `type` 为空或值域外**：类型写 `-`（schema 已把非法值归一为空串）。
- **函数无 `related_concepts`**：关联概念写 `-`。
- **标题/描述含 `|`、`\n`、`` ` ``**：表格单元格内 `|` 转义为 `\|`、换行替换为空格。
- **`params` / `response` 为空或非空**：一律不输出（与内容无关，纯口径）。
- **本体是空壳**（无关系/行为/函数/规则）：四节仍输出，各节正文写 `-` 并在章末统计行写 0。
- **同名技能重复生成**：覆盖写（既有 `write_skill_md` 语义），不产生副本。
- **同名并发生成**：以最后写入者为准（与现状一致，本期不引入锁）。

## Requirements *(mandatory)*

### 输出结构（唯一契约）

```text
---
name: <skill_name>
description: <入参简介，或自动推导的一句>
---

# <本体名称>本体技能

## 1 本体关系网络（五元组）
| 行为（左端） | 概念（左端） | 关系 | 概念（右端） | 行为（右端） |
|---|---|---|---|---|
<每条关系一行>

共 <C> 个概念、<R> 条关系、<B> 个行为。

## 2 本体行为定义（关联概念）
### <行为名>（<中文名>）
- **所属概念**：...
- **类型**：command（写入类）/ query（查询类）
- **行为描述**：...
- **执行方式**：直接调用同名 MCP 工具 `<行为名>`

## 3 本体函数定义（关联概念）
### <函数名>（<中文名>）
- **类型**：VALIDATION（校验型）/ CALCULATION（计算型）/ TRANSFORMATION（变换型）/ DERIVATION（推导型）/ MODEL（模型型）/ -
- **函数描述**：...
- **关联概念**：...
- **调用方式**：由关联规则在行为执行时自动调用

## 4 本体规则定义（关联函数）
### <规则名>（<中文名>）
- **触发位置**：前置（行为执行前校验）/ 后置（行为执行后校验）
- **所属行为**：...
- **关联函数**：...
- **规则描述**：...
- **数据补充**：...（无则 -）
- **判定与提示**：
  - 通过：...
  - 不通过：...
```

### Functional Requirements

- **FR-001**：生成端点 MUST NOT 调用 `llm_text`，MUST NOT 读取模板文件；渲染全程为纯函数。
- **FR-002**：输出 MUST 恰好包含 4 个二级业务章节，标题与顺序固定为
  `## 1 本体关系网络（五元组）`、`## 2 本体行为定义（关联概念）`、`## 3 本体函数定义（关联概念）`、
  `## 4 本体规则定义（关联函数）`；不得新增"概念属性""重要业务流程""本体基本信息"等章节。
- **FR-003**：五元组 MUST 一人一条关系，五列固定为「行为、概念、关系、概念、行为」；
  关系列格式 `关系名（中文标题）·基数`，方向恒为 `relations.source → relations.target`。
- **FR-004**：五元组两端行为 MUST 取 `behaviors[].concept` 等于该概念的行为，按本体顺序以「；」连接；
  无行为 MUST 输出 `-`；MUST NOT 编造行为。
- **FR-005**：第 2 节 MUST 覆盖全部 `behaviors[]`，每项含所属概念、类型、描述、执行方式（工具名即行为名）；
  MUST NOT 输出 `params` / `response`（不出现"输入参数""输出结构"字样，也不出现 JSON 代码块）。
- **FR-006**：第 3 节 MUST 覆盖全部 `functions[]`，每项含类型、描述、关联概念、调用方式；MUST NOT 输出 `params` / `response`。
- **FR-007**：第 4 节 MUST 覆盖全部 `rules[]`，每项含触发位置、所属行为、关联函数、规则描述、
  数据补充、通过/不通过文案（文案原样取自 `rule_design.pass_message` / `fail_message`）。
- **FR-008**：所有字段 MUST 原样取自本体数据，不增删、不改写、不翻译专有名词；`op_type` 空 MUST 按 `query`
  处理（与运行期 `_resolve_op_type` 同口径）。
- **FR-009**：正文 MUST NOT 出现 JSON 代码块；frontmatter 的 `description` 含冒号/引号/换行时，
  MUST 写成 YAML 双引号标量（`json.dumps(..., ensure_ascii=False)` 形式），保证回读一致。
- **FR-010**：条目顺序 MUST 等于本体 YAML 中的列表顺序，禁止排序（保证 diff 稳定、与用户在页面上的顺序一致）。
- **FR-011**：表格渲染 MUST 转义 `|`（`\|`）并把换行替换为空格，避免破坏列数。
- **FR-012**：同一本体 + 同一 `skill_name` + 同一 `description` 的两次渲染结果 MUST 逐字节相同。
- **FR-013**：REST 契约 MUST 保持不变：`POST /api/ontologies/{ontology_id}/skills/{skill_name}/generate`，
  请求体 `{description}`，响应 `{message, skill_name, content}`，`skill_name` 校验规则不变。
- **FR-014**：生成 MUST 在未配置 `LLM_API_KEY` 时可用；删除"未配置 Key → 400"的分支。
- **FR-015**：`metadata` 四元组 MUST 仍由 `skill_store.stamp_metadata` 在落盘前注入，渲染器只负责
  `name` / `description` 与正文。
- **FR-016**：退役资产 MUST 删除且全仓无引用：`skill_template.md`、`prompts/skill_generate.py`、
  `config` 中的 `SKILL_GENERATE_*`、`skill_store.read_skill_template`/`SKILL_TEMPLATE_PATH`/
  `validate_generated_skill`、`ontology_summary.build`（保留 `format_constraint`）。
- **FR-017**：前端生成弹窗文案 MUST 改为"按本体生成"，不再暗示模型生成；后端错误语义变化
  （不再有"未配置 LLM API Key"）时，前端提示不得再指向 API Key。

### Key Entities

- **OntologyData（只读输入）**：`concepts[]`、`relations[]`、`behaviors[]`、`functions[]`、`rules[]`；
  渲染只消费上述五个集合，不读 `processes`、`securities`、属性明细。
- **渲染上下文**：`skill_name`（英文、由路径参数提供）、`description`（可空）、`ontology_name`、
  `scenario_name`（仅用于自动简介与标题）。
- **SKILL.md（输出）**：frontmatter（name/description/metadata）+ 四节正文。

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**：生成耗时 ≤ 50ms（纯内存渲染，不含磁盘写入）；现状 LLM 路径为秒级。
- **SC-002**：对 `原材料采购和库存` 本体，6 概念/5 关系/8 行为/6 函数/4 规则在输出中的覆盖率 **100%**。
- **SC-003**：同一输入连续渲染 100 次，输出哈希 **1 个**（完全一致）。
- **SC-004**：未配置 `LLM_API_KEY` 时生成成功率 **100%**（现状 0%）。
- **SC-005**：`test_skill_render.py` 覆盖结构断言（章节数=4、五元组列数=5、条目数=本体条数）、空值分支、
  转义分支与快照；新增用例 **≥12**，全部通过。
- **SC-006**：全仓 grep 五个退役符号均为 0 命中；core 测试套件全绿。

## Assumptions

- 技能只服务"给外部智能体读懂本体"这一用途，不需要叙事性说明；因此无"关系体系逻辑说明""重要业务流程"等归纳段落。
- 行为/函数的 `params`、`response` 属于工具调用契约（`inputSchema`/`outputSchema` 已有），
  技能正文不再重复，避免同一份结构在两处漂移。
- 规则的设计期条件树（`rule_design.groups`）属执行细节，技能正文只给通过/不通过文案，不展开条件。
- `ontology.yaml` 是唯一事实源，渲染不读 `data_engines.yaml`、`securities.yaml`。
- 既有 SKILL.md（旧 6 节）由用户重新生成或手工迁移，本期不做批量改写。

## Out of Scope

- 不做"AI 润色/补写业务说明"的可选开关；不产出"关系体系逻辑说明""重要业务流程"等叙述段落
  （人工补写 / 局部 LLM / 启发式统计三种替代方案均已于 2026-12-10 否决，见「术语与边界」）。
- 不改技能存储结构（仍是 `<scenario>/<ontology>/skills/<skill>/SKILL.md`）。
- 不改前端列表/编辑/保存/下载接口。
- 不引入 Markdown 渲染库或模板引擎（纯字符串拼接）。
