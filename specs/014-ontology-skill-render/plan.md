# Implementation Plan: 本体技能确定性渲染（无模板）

**Feature Branch**: `014-ontology-skill-render`

**Date**: 2026-12-10

**Spec**: `specs/014-ontology-skill-render/spec.md`

**Input**: 技能输出固定四节（关系五元组 / 行为 / 函数 / 规则），不再使用技能模板与 LLM

**Revision（2026-12-20）**: 输出契约由四节改为**三节**（本体概念 / 本体概念属性 / 本体对象关系），
对象关系去掉行为列；行为、函数、规则不再输出。本文档 D4 / D5 / D12 / D15 与四节、五元组相关的描述
已被本修订与下方「Rendering Contract」取代；其余决策（确定性渲染、零模型、纯函数、转义、metadata 分工、
接口契约不变）继续有效。

---

## Summary

把 `POST /api/ontologies/{ontology_id}/skills/{skill_name}/generate` 从「读模板 → 拼提示词 → 调 LLM →
清洗对话残留 → 校验」改为「读本体 → 纯函数渲染 → 落盘注入 metadata」。新增 `services/skill_render.py`，
由 4 个渲染函数 + 1 个组装函数组成，全部为纯函数（无 I/O、无全局状态、不依赖 HTTP）。
同时退役模板文件、技能提示词、只为提示词服务的摘要器与"防 LLM 废话"的校验函数。

技术收益：输出可回归（逐字节稳定）、无 `LLM_API_KEY` 依赖、毫秒级、字段 100% 保真。

## Technical Context

**Language/Version**：Python 3.12（core-backend）

**Primary Dependencies**：FastAPI、Pydantic v2（已存在，不新增依赖）

**Storage**：文件系统 `.data/onto_market/<场景>/<本体>/ontology.yaml` 与 `skills/<skill>/SKILL.md`

**Testing**：`core-backend/tests/`（stdlib `unittest` 平行目录树，与 co-located 条款存在存量偏差，
沿用现状并在 tasks 中说明）

**Target Platform**：Linux 容器（`optonto-core-backend`，端口 8001），无浏览器依赖

**Project Type**：单服务（core-backend）内部改动 + 一处前端文案调整

**Performance Goals**：单次渲染 ≤ 50ms（实测 6 概念 / 5 关系 / 8 行为 / 6 函数 / 4 规则约 1ms）

**Constraints**：
- 不新增第三方依赖（章程「技术治理与依赖管控」）；
- 不引入模板引擎/Markdown 库；
- 输出必须可被既有 `skill_store` 元数据注入与 `format_ok` 校验接受；
- 现有 REST 契约字段与状态码不变（除"未配置 LLM Key → 400"消失）。

**Scale/Scope**：当前界面可见本体最大规模为 6 概念 / 5 关系 / 8 行为 / 6 函数 / 4 规则，单文件 < 40KB。

## Constitution Check

*GATE: 实现前通过；实现后再核对一次。依据 `.specify/memory/constitution.md` v1.2.0。*

| 原则 | 本方案如何满足 | 结论 |
|---|---|---|
| **I 前端组件化与代码质量** | 前端只改生成弹窗文案（不改结构、不加组件）；无 `any`、无渲染期昂贵计算 | PASS |
| **II 后端分层与代码质量** | 渲染逻辑落在 `services/skill_render.py`（纯函数），router 只做参数校验与转发；不直连 repository、不写文件；单文件预估 ≤ 300 行；不跨越模块引用下划线私有符号（见 D11） | PASS |
| **III 测试强制覆盖** | 新增 `tests/test_skill_render.py`：结构断言 + 空值分支 + 转义分支 + 幂等 + 快照；端点级用例验证"不调用 LLM"；无占位测试 | PASS |
| **IV 无障碍与交互体验** | 生成仍为同步调用，前端保持 loading/成功/失败三态；文案从"AI 生成"改为"按本体生成" | PASS |
| **V 性能标准** | 纯字符串拼接，复杂度 O(条目数)；远低于 100ms；破坏性操作（覆盖写）沿用既有二次确认 | PASS |
| **VI 数据一致性与接口契约** | 契约字段不变（FR-013）；输出与本体数据同源同值（FR-008）；不新增无消费者字段；渲染失败抛 `errors` 域错误，不得 2xx 掩盖 | PASS |

> 治理检查：不新增依赖，因此无需"选型理由/替代方案"说明；文档全部中文；测试沿用 core 现状（平行 `tests/` 树）。

## Project Structure

### Documentation (this feature)

```text
specs/014-ontology-skill-render/
├── spec.md        # 本任务的需求（四节结构 + 确定性 + 清理）
├── plan.md        # 本文件（设计决策 D1–D16、契约、影响面）
└── tasks.md       # 任务分解与验收命令
```

### Source Code（改动清单）

```text
core-backend/
├── services/
│   ├── skill_render.py          # 新增：四节渲染纯函数 + 组装
│   ├── skill_store.py           # 改：删 read_skill_template / SKILL_TEMPLATE_PATH / validate_generated_skill
│   ├── ontology_summary.py      # 改：删只为 LLM 服务的 build 与相关常量；保留 format_constraint
│   ├── op_type.py               # 新增：公开 resolve_op_type（原 _resolve_op_type 迁移，见 D11）
│   └── __init__.py              # 改：_resolve_op_type 改为委托 op_type.resolve_op_type
├── routers/
│   └── skills.py                # 改：generate 端点换成渲染 + 落盘，去掉 prompt/llm/清洗
├── prompts/
│   └── skill_generate.py        # 删除
├── config.py                    # 改：移除 SKILL_GENERATE_* 导出
└── tests/
    ├── test_skill_render.py     # 新增
    └── test_skills_api.py       # 新增（端点级：不调 LLM、契约不变）

.data/templates/skill_template.md  # 删除

frontend/src/components/Design/SkillManagement.tsx  # 改：生成弹窗文案
```

## Design Decisions

### D1 用渲染代替生成

四节内容无一处需要"写作"：全部是对 `OntologyData` 字段的格式化。用 LLM 抄写结构化 JSON 是不可控环节
（漏字段/改类型/编造），而代码渲染天然保真、可断言、零成本。**放弃 LLM 不是能力退化**，因为本任务已删除
所有需要模型参与的章节（归纳性说明、业务流程叙述）。

术语按 spec「术语与边界」执行：**格式常量硬编码 + 业务内容数据驱动 + 零模型调用**。
"关系体系逻辑说明""重要业务流程"两段不产出；人工补写、局部 LLM、启发式统计三种替代已于 2026-12-10 否决。

### D2 新增独立模块 `services/skill_render.py`

对外只暴露两个名字：

```python
def render_skill(data, *, skill_name: str, description: str | None,
                 ontology_name: str, scenario_name: str) -> str
def default_description(*, ontology_name: str, scenario_name: str, counts: Counts) -> str
```

内部按节拆分 `_render_relations / _render_behaviors / _render_functions / _render_rules` 与
`_labeled / _cell / _concept_label / _bullet` 等小工具。纯函数、无参数副作用、无全局可变状态。

### D3 输入用 `OntologyData`（已归一），不二次解析 YAML

`services.load_ontology_data` 已把 YAML 归一为 Pydantic 模型（`op_type` 空已归一、`type` 非法已归空）。
渲染直接消费模型，避免第二套解析口径；也避免渲染器依赖文件路径。

### D4 五元组口径（本设计的核心歧义点，已定）

- **一行 = 一条 `relations[]` 记录**，五列：`行为(左) | 概念(左) | 关系 | 概念(右) | 行为(右)`。
- `行为(左/右)` = `behaviors[].concept` 等于该端概念的行为名，**按本体顺序**，多值以「；」连接，无值写 `-`。
- `关系` = `名称（中文标题）·基数`；标题为空时写 `名称·基数`；基数缺失写 `-`。
- 方向恒为 `source → target`，不反转、不合并同源关系。
- 概念单元格 = `名称（中文标题）`；标题为空写 `名称`；概念不在 `concepts[]` 中时标题位写 `-`。
- 该口径可 100% 由数据推导；`CustomerOrder`（无行为）自然落成 `-`，无需模型判断。

### D5 章节标题常量单点

四个标题定义为模块常量 `SECTION_TITLES`，测试直接 import 比对，避免测试里再抄一遍字符串（防漂移）。

### D6 顺序 = 本体顺序（不排序）

条目按 YAML 列表顺序输出：用户在页面上看到的顺序、关系方向、行为分组都与文件一致，且 diff 稳定。
若将来要求按名称排序，只改 `_ordered()` 一处。

### D7 缺失值策略统一为 `-`

空字符串、`None`、空列表 → `-`（唯二例外：`params`/`response` 空对象输出 `{}`，表示"确实没有入参/输出"）。
不用 `无`、`N/A`、空串，避免下游解析歧义。

### D8 不输出 `params` / `response`（2026-12-10 追加口径）

行为与函数的**输入参数、输出结构一律不进技能正文**。理由：这两份结构是工具调用契约，
权威源是 MCP 工具的 `inputSchema`/`outputSchema`；在 SKILL.md 里再抄一份等于造第二个真相源，
本体一改就会与工具实际 schema 漂移。因此删除 `_json_bullet` 工具函数，正文亦不得出现 `json` 代码块。

### D9 转义策略

表格单元格：`|` → `\|`，`\n` → 空格，连续空白折叠为一个空格；标题行（`###`）同样做换行替换。
正文已无代码块，不再有"代码块内不转义"的分支。

### D10 frontmatter 与 metadata 分工不变

渲染器只产 `name` / `description` 两行 + 正文；`metadata` 四元组仍由 `skill_store.stamp_metadata` 注入，
`write_skill_md`、`with_description`、`description_of`、`format_ok` 一律不动。
`default_description` 生成的简介形如：
`《生产调度》/《原材料采购和库存》本体技能：5 条概念关系、8 个行为、6 个函数、4 条规则`
（`counts` 由数据计算，不写死）。

### D11 解除私有符号依赖：新增 `services/op_type.py`

`services/__init__.py` 里的 `_resolve_op_type` 是下划线私有符号（章程禁止跨模块引用）。
渲染器需要"op_type 为空 → query"的同一口径，因此：

- 新增 `services/op_type.py::resolve_op_type(behavior) -> str`：`behavior.op_type in ("command", "query")`
  则原样返回，否则返回 `"query"`（与现有实现逐字等价）；
- `services/__init__.py::_resolve_op_type(behavior)` 改为一行委托 `return op_type.resolve_op_type(behavior)`，
  保持既有所有调用点行为不变；
- 渲染器 `from services.op_type import resolve_op_type`，直接传 behavior 对象（已持有）。

（不把逻辑复制一份到渲染器，避免"空 op_type"在两侧口径漂移。）

### D12 函数类型与行为类型标签表

```python
FUNCTION_TYPE_LABELS = {
    "VALIDATION": "校验型", "CALCULATION": "计算型",
    "TRANSFORMATION": "变换型", "DERIVATION": "推导型", "MODEL": "模型型",
}
OP_TYPE_LABELS = {"command": "command（写入类）", "query": "query（查询类）"}
```

未知/空值 → `-`（不抛错：类型是描述性字段，不应阻断生成）。

### D13 端点改造（`routers/skills.py`）

```python
sc_name, on_name = await get_ontology_names(ontology_id)     # 既有，404 语义不变
data = load_ontology_data(sc_name, on_name)                  # 既有
meta = _skill_meta(ontology_id, sc_name, on_name)            # 既有

content = skill_render.render_skill(
    data, skill_name=skill_name,
    description=description or None,
    ontology_name=on_name, scenario_name=sc_name,
)
if description.strip():
    content = skill_store.with_description(content, description.strip()) or content
content = skill_store.stamp_metadata(content, meta) or content
skill_store.write_skill_md(sc_name, on_name, skill_name, content)
return {"message": "技能已生成", "skill_name": skill_name, "content": content}
```

删除：`read_skill_template()`、`ontology_summary.build`、`SKILL_GENERATE_*` 的导入与 `format` 调用、
`llm_text` 调用、`load_env()`/`llm_text` 的 import、对话残留清洗（第 134-142 行）、
`validate_generated_skill` 调用（第 144-148 行）、"未配置 LLM API Key" 分支（第 131-132 行）。
同时改写模块 docstring（第 1-5 行）——它现在写的是"CRUD + LLM 生成"且声称"经 ontology_summary（纯函数）"，
这两句在改造后都不成立。
保留：`skill_name` 校验（第 103-106 行）、`with_description`、`stamp_metadata` 注入顺序、响应键与消息文案。

### D14 退役清单与理由

| 资产 | 退役理由 | 复查方式 |
|---|---|---|
| `.data/templates/skill_template.md` | 唯一消费者是生成 prompt | `grep -r skill_template` 0 命中 |
| `prompts/skill_generate.py` + `config.SKILL_GENERATE_*` | 不再需要提示词 | `grep -r SKILL_GENERATE` 0 命中 |
| `ontology_summary.build` 及其专用常量 | 只为喂模型而存在 | `grep -r "summary.build"` 0 命中；`format_constraint` 仍在且被 `ontology_refs` 使用 |
| `skill_store.read_skill_template` / `SKILL_TEMPLATE_PATH` | 同上 | 同上 |
| `skill_store.validate_generated_skill` | 渲染不会产出"好的，以下是…"这类残留 | 保存路径本就不经它，删除后 `test_skills_contract.py` 不受影响 |

**保留**：`services/ontology_summary.py::format_constraint`（`ontology_refs.py` 依赖）、
`services/__init__.py::_resolve_op_type`（改为委托）、`skill_store.format_ok`（手工编辑仍需要）。

### D15 测试策略

- `tests/test_skill_render.py`（新）：用固定构造的 `OntologyData`（不读真实文件，避免测试与数据耦合）覆盖
  四节结构、五元组口径（含无行为概念、多行为排序、方向）、空值、转义、**不输出参数/输出结构**、
  幂等（10 次哈希一致），以及空本体的整篇快照。
- `tests/test_skills_api.py`（新）：FastAPI TestClient 调生成端点，`mock.patch("llm_utils.llm_text")`
  断言**未被调用**；断言响应键集合、`skill_name`、正文四节标题；再覆盖未配置 `LLM_API_KEY` 仍 200。
- 既有 `test_skills_contract.py`：不得修改断言（验证元数据与简介注入未受影响）。

### D16 存量 SKILL.md

`raw-material-inventory/SKILL.md` 现为旧 6 节。本期不写迁移脚本，任务里安排"生成一次 + 人工比对"，
作为真实的端到端验收（同时验证前端查看 Markdown 渲染正常）。

## Rendering Contract（渲染契约，2026-12-20 三节版）

输出骨架（**测试与实现共用此口径**）：

```text
---
name: {skill_name}
description: {description 或自动简介}
---

# {ontology_name}本体技能

## 1 本体概念

| 中文名 | 英文名 | 描述 |
|---|---|---|
| {title 或 -} | {name 或 -} | {description 或 -} |

## 2 本体概念属性

### {概念英文名}（{概念中文名}）

| 中文名 | 英文名 | 类型 | 约束 |
|---|---|---|---|
| {title 或 -} | {name 或 -} | {type 或 -} | {format_constraint 或 -} |

（概念无有效属性时，标题下正文写 `-`；属性取 `inheritance.effective_map` 的有效属性）

## 3 本体对象关系

| 概念（左） | 关系 | 概念（右） |
|---|---|---|
| {概念（标题）} | {关系名（标题）·基数} | {概念（标题）} |

共 {C} 个概念、{A} 个属性、{R} 条对象关系。
```

**空集合**：三节恒输出；某节为空时正文写 `-`，不留空标题。
**不输出**：行为列、行为/函数/规则章节、`concept_relations`、`params`/`response`、叙述段落。
**自动简介**：`《场景》/《本体》本体技能：{C} 个概念、{A} 个属性、{R} 条对象关系`。
**渲染函数结构**：`_render_concepts` / `_render_attributes` / `_render_object_relations` + `render_skill`；
约束文本复用 `services.ontology_summary.format_constraint`，属性集合来自 `services.inheritance.effective_map`。

## 影响面与风险

| 风险 | 影响 | 缓解 |
|---|---|---|
| 前端仍显示"AI 生成"字样，用户以为模型坏了 | 体验误解 | tasks 中安排文案改动（P2） |
| 旧技能文件与新结构不一致 | 同一本体两种格式并存 | 任务 T014 重新生成一次并比对 |
| 删除 `ontology_summary.build` 误伤其他调用 | 导入错误 | 删除前 grep；`format_constraint` 明确保留 |
| 五元组行为列口径理解偏差 | 输出语义错误 | spec FR-003/FR-004 + D4 已固化，并以 3 条单测锁死 |
| 技能正文缺少参数/输出信息 | 智能体需自行看工具 schema | 2026-12-10 已确认按此口径执行；参数结构由 MCP `inputSchema` 提供 |

## 后续（不在本期）

- 若用户需要"业务说明/流程建议"段落，可在四节之外增加一个**由人填写**（前端编辑）的小节，而不是回到 LLM 整篇生成。
- 若需要技能正文的 diff/版本管理，可在 `write_skill_md` 前存一份历史快照。
