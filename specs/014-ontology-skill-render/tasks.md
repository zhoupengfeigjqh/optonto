# Tasks: 本体技能确定性渲染（无模板）

**Feature**: `014-ontology-skill-render`
**Plan**: `specs/014-ontology-skill-render/plan.md`
**Spec**: `specs/014-ontology-skill-render/spec.md`

**测试组织说明**：core-backend 现状为 stdlib `unittest` + `tests/` 平行目录树（与章程「测试与源文件同目录」
存在存量偏差），本期沿用现状，新增用例统一落在 `core-backend/tests/`。

**实施顺序**：Phase 1 → 2（TDD）→ 3 → 4 → 5。Phase 2 内 T004–T008 必须"先写断言再写实现"。

---

## Phase 1：前置重构（解除私有依赖）

- [x] **T001** [P] 新增 `core-backend/services/op_type.py`
  - 内容：`resolve_op_type(behavior) -> str`（`op_type in ("command","query")` 原样返回，否则 `"query"`）
  - 依据：plan D11；逻辑从 `services/__init__.py:140-148` 原样迁移，语义不得变化

- [x] **T002** [P] `services/__init__.py::_resolve_op_type` 改为委托 `op_type.resolve_op_type`
  - 保留私有函数外壳（既有调用点不动）：`def _resolve_op_type(raw): return op_type.resolve_op_type(raw)`
  - 验收：`python -m pytest tests/test_ontology_template.py tests/test_behavior_response.py -q` 无回归
    （这两个文件直接断言 `op_type` 归一结果，能证明委托未改变行为）

- [x] **T003** [P] 建立 `core-backend/tests/test_skill_render.py` 骨架 + 固定 fixture
  - fixture（内联构造 `OntologyData`，不读真实文件）：3 概念（其一**无行为**、其一挂 **2 个**行为）、
    2 条关系（方向相反各一）、2 行为（1 个 `op_type=""`、1 个 `command`）、1 函数（`related_concepts` 2 个）、
    1 规则（`position="前置"`、带 `pass_message`/`fail_message`）、外加一组"全空集合"实例
  - 禁止占位测试：每条断言先落地再进入 Phase 2

## Phase 2：渲染器（TDD）

- [x] **T004** `_render_relations`：五元组表
  - 断言：表头 5 列固定；行数 = `len(relations)`；无行为概念写 `-`；多行为按本体顺序「；」连接；
    关系列 `名称（标题）·基数`；方向不反转；标题含 `|` 时转义后单元格数仍为 5
  - 覆盖 spec 场景 2/3/4、FR-003/FR-004/FR-011

- [x] **T005** `_render_behaviors`：`### 名称（标题）` + 所属概念/类型/描述/执行方式
  - 断言：条目数 = `len(behaviors)`；`op_type=""` 渲染为 `query（查询类）`；`concept` 为空写 `-`；
    执行方式固定为"直接调用同名 MCP 工具 `<name>`"；**不含输入参数/输出结构**
  - 覆盖 FR-005/FR-008/D12

- [x] **T006** `_render_functions`：`### 名称（标题）` + 类型/描述/关联概念/调用方式
  - 断言：`type` 未知值写 `-`；`related_concepts` 空写 `-`；
    条目数 = `len(functions)`；**不含输入参数/输出结构**
  - 覆盖 FR-006/D12

- [x] **T007** `_render_rules`：`### 名称（标题）` + 位置/所属行为/关联函数/描述/数据补充/判定提示
  - 断言：`position` 未知值写 `-`；`related_functions` 多值「、」连接；`rule_design` 缺失时通过/不通过均为 `-`；
    文案原样（不得改写标点）
  - 覆盖 FR-007

- [x] **T008** `render_skill` 组装
  - 断言：frontmatter 仅 `name`/`description` 两行；二级标题恰为 `SECTION_TITLES` 四个且顺序固定；
    章末统计行数字与数据一致；四节在空集合下仍存在且正文为 `-`；`\n` 结尾单换行
  - 幂等：同一输入渲染 10 次，`hashlib.sha256` 结果唯一（SC-003）
  - 快照：首次运行人工评审后把整篇写入 `tests/fixtures/skill_render_expected.md`，后续逐字节比较
  - 覆盖 FR-002/FR-009/FR-010/FR-012/SC-002

- [x] **T009** `default_description`
  - 断言：未传 description 时输出 `《场景》/《本体》本体技能：{R} 条概念关系、{B} 个行为、{K} 个函数、{M} 条规则`；
    计数为 0 时仍成句；传了 description 时原样使用（不截断、不改写）

## Phase 3：端点接线

- [x] **T010** 改造 `core-backend/routers/skills.py::generate_skill`
  - 删除：`read_skill_template`（112 行）、`ontology_summary.build`（113 行）、`SKILL_GENERATE_*` 导入与
    `prompt.format`（115-127 行）、`llm_text` 与"未配置 Key"分支（129-132 行）、对话残留清洗（134-142 行）、
    `validate_generated_skill` 调用（144-148 行）；连带删除顶部 `from llm_utils import load_env, llm_text`
    与 `load_env()`（16、21 行）
  - 改写模块 docstring（1-5 行）：去掉"LLM 生成"与"经 ontology_summary"两处已不成立的描述
  - 保留：`skill_name` 校验（103-106 行）、`get_ontology_names`/`load_ontology_data`、`with_description`、
    `stamp_metadata` 顺序、响应键 `{message, skill_name, content}`
  - 依据：plan D13；FR-013/FR-014/FR-015

- [x] **T011** 新增 `core-backend/tests/test_skills_api.py`
  - 用例：① 生成 200 且响应键集合 = `{message, skill_name, content}`；② `mock.patch` 掉
    `llm_utils.llm_text` 断言**调用次数为 0**；③ 未设 `LLM_API_KEY` 仍 200；④ `skill_name` 非法仍 400；
    ⑤ 本体不存在仍 404；⑥ 正文含四个二级标题且不含"概念详情/重要业务流程"

- [x] **T012** 既有测试回归：`python -m pytest tests/test_skills_contract.py -q` 不改断言直接通过

## Phase 4：退役资产（按 plan D14 清单）

- [x] **T013** [P] 删除 `.data/templates/skill_template.md`；删除 `skill_store.read_skill_template`、
  `SKILL_TEMPLATE_PATH` 及相关路径常量

- [x] **T014** [P] 删除 `core-backend/prompts/skill_generate.py`；清理 `config.py` 的 `SKILL_GENERATE_*` 导出

- [x] **T015** [P] 删除 `skill_store.validate_generated_skill`；删除 `ontology_summary.build` 及其专用常量
  - **不得删除** `ontology_summary.format_constraint`（`services/ontology_refs.py` 依赖）

- [x] **T016** 清洁度复查（命令见下），并把结果写回本文件

## Phase 5：端到端与前端

- [x] **T017** 用真实本体跑一次生成：`生产调度/原材料采购和库存` → `raw-material-inventory`
  - 结果：纯函数渲染 18308 字符 / 914 行 / **0.5ms**（SC-001 达标）；接口落盘后 23893 字符（含 metadata 与自动简介）
  - 核对：6 概念 / 5 条关系 / 8 行为 / 6 函数 / 4 规则全部出现；`CustomerOrder` 所在关系左端行为为 `-`；
    `CreatePurchaseRecord` 的 params 与 `ontology.yaml` 逐字段一致

- [x] **T018** [P] 前端文案：`frontend/src/components/Design/SkillManagement.tsx` 生成弹窗
  - 按钮 "智能生成" → "按本体生成"；新增一行说明"正文按当前本体直接渲染四节…不调用模型"
  - 简介输入占位改"留空则按本体数据自动生成"；该组件无既有单测，`tsc --noEmit` 0 错误

- [x] **T019** [P] 文档对齐：`specs/013-database-interfaces` 与 `specs/012-*` 内**无**技能模板/LLM 生成描述，
  无需标注；`specs/003`、`specs/006` 中的模板引用属历史记录，按原样保留

- [x] **T020** 重建镜像并验收：镜像已重建、容器已重启；真实调用
  `POST /api/ontologies/1/skills/raw-material-inventory/generate` 返回 200 且正文四节齐全

## 验证命令

```powershell
# 1. 单测（新增 + 既有）
cd core-backend; python -m pytest tests/test_skill_render.py tests/test_skills_api.py tests/test_skills_contract.py -q

# 2. 全量回归（core）
python -m pytest -q

# 3. 退役符号必须 0 命中
cd ..; git grep -n "skill_template\|SKILL_GENERATE\|read_skill_template\|validate_generated_skill\|ontology_summary.build"

# 4. 前端（仅文案改动，该组件无单测 → 用类型检查兜底）
cd frontend; npx tsc --noEmit

# 5. 端到端
cd ..; docker compose build optonto-core-backend; docker compose up -d optonto-core-backend
```

## 完成标准（Definition of Done）

- [x] SC-001~SC-006 全部满足（耗时 0.5ms、条目覆盖 100%、幂等 10/10 哈希一致、无 Key 可生成、新增 28 用例、退役符号 0 命中）
- [x] 追加口径：正文不含输入参数/输出结构（落盘文件 0 命中 `输入参数|输出结构|json`）
- [x] `git grep` 五个退役符号 0 命中（唯一残留是 `ontology_refs.py` 的历史注释，已改写），`format_constraint` 仍被引用
- [x] 新技能 SKILL.md 四节齐全，五元组每行 5 列，条目数与本体一致（6/5/8/6/4）
- [x] 前端文案不再暗示模型生成（`tsc --noEmit` 无错误；该组件无单测，见 T018 说明）
- [x] 本文件所有任务勾选，回归数字记录在下方

## 2026-12-20 修订：三节输出（概念 / 概念属性 / 对象关系）

**用户口径**：技能只输出 3 部分——① 本体概念（中文、英文、描述）；② 本体概念属性（中文、英文、类型、约束）；
③ 本体对象关系（概念（左）--关系名（基数）--概念（右））。不输出行为、函数、规则。

- [x] **T021** 重写 `core-backend/services/skill_render.py`
  - `SECTION_TITLES` 改为三节；新增概念表（3 列）与概念属性表（4 列，按概念分组）；
  - 对象关系表改为 3 列，删除行为分组与行为/函数/规则章节及其常量、`op_type` 依赖；
  - 属性取 `services.inheritance.effective_map` 的有效属性，约束复用 `ontology_summary.format_constraint`；
  - 章末统计行与 `default_description` 改为概念/属性/对象关系计数。
- [x] **T022** 重写 `core-backend/tests/test_skill_render.py`
  - 覆盖三节标题与顺序、空本体快照、概念 3 列、属性 4 列与约束文本、继承属性合并与收窄、
    关系 3 列与方向、竖线/换行转义、空值占位符、幂等；断言正文不含行为/函数/规则。
- [x] **T023** 更新 `core-backend/tests/test_skills_api.py`
  - 契约用例改为三节断言；fixture 精简为概念/属性/对象关系；其余 LLM 零调用、404/400、metadata 注入断言不变。
- [x] **T024** [P] 更新 `frontend/src/components/Design/SkillManagement.tsx`
  - 生成弹窗文案由「四节（概念关系五元组、行为、函数、规则）」改为「三节（本体概念、概念属性、对象关系）」。
- [x] **T025** 同步文档：`specs/014-ontology-skill-render/spec.md` 与 `plan.md` 输出契约改为三节。

### 修订回归记录（2026-12-20）

| 项 | 结果 |
|---|---|
| 技能渲染 + 端点 + 契约测试 | `46 passed`（`test_skill_render.py` / `test_skills_api.py` / `test_skills_contract.py`） |
| core 全量单测 | `945 passed` |
| 前端类型检查 | `npx tsc --noEmit` 0 错误 |
| 真实本体试渲染 | `原材料采购和库存`：6 概念 / 14 属性 / 7 对象关系，三节齐全，无行为/函数/规则章节 |

## 回归记录

**2026-12-10 追加口径（用户要求）**：技能正文不再输出行为/函数的**输入参数**与**输出结构**。

- 代码：删除 `_json_bullet` 与其调用点（`services/skill_render.py`），正文不再出现 `json` 代码块；
- 测试：`test_params_and_response_not_rendered` 锁死"不出现 `输入参数`/`输出结构`/`json`/参数名"；
- 体积：真实本体渲染由 18308 字符降至 **4741 字符**（166 行）；
- 文档：spec FR-005/FR-006/FR-009、plan D8/D9 与渲染契约已同步。

**2026-12-10 实施完成**

| 项 | 结果 |
|---|---|
| core 全量单测 | **696 passed**（改造前 668，新增 21 渲染 + 7 端点） |
| 渲染器单测 | `tests/test_skill_render.py` 21 passed |
| 端点单测 | `tests/test_skills_api.py` 7 passed（含"路由不再持有 llm_text"结构断言） |
| 既有技能契约 | `tests/test_skills_contract.py` 17 passed，未改断言 |
| 渲染耗时 | 0.5ms（6 概念 / 5 关系 / 8 行为 / 6 函数 / 4 规则，18308 字符） |
| 退役符号 | `git grep` 0 命中 |
| 镜像 | `optonto-core-backend` 2026-12-10 重建并重启 |
| 真实端点 | `POST /api/ontologies/1/skills/raw-material-inventory/generate` → 200，四节齐全，已落盘 |
| 前端 | `tsc --noEmit` 0 错误 |
