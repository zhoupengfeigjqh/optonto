# Tasks: 退役本体「流程（processes）」

**Spec**: `specs/015-retire-processes/spec.md`
**Plan**: `specs/015-retire-processes/plan.md`

实施顺序：T001 → T002 → T003 → T004 → T005 → T006 → T007。T003 内部必须"提示词 + 模板"同批完成。

---

## Phase 1：数据模型与后端

- [x] **T001** 数据模型与校验
  - `schemas/__init__.py`：删 `ProcessStep` / `ProcessItem` / `OntologyData.processes`
  - `services/validators.py`：删 `ProcessItem` import 与 `validate_process`

- [x] **T002** 接口层与调用点
  - 删 `routers/processes.py`；`routers/__init__.py` 与 `main.py` 去 import 与 `include_router`
  - `routers/deploy.py::_MERGE_SECTIONS` 去 `"processes"`（注意 `getattr` 无默认值）
  - `routers/chat.py`：空节 pop 键与生成统计行各去一项
  - `services/context_compactor.py::_DIGEST_KEYS_BY_NAME` 去 `"processes"`

## Phase 2：提示词与模板（同批）

- [x] **T003** 断掉生成源
  - `.data/templates/onto_template.yaml`：删 `processes:` 示例段
  - `prompts/ontology_generate.py:72`：一级节枚举去 `processes`
  - `prompts/analysis.py`：删阶段7 整节 → 阶段8 改阶段7 → "共 8 条"改"共 7 条" → 删第7条表格与填写要求 →
    第8条改第7条 → 删阶段1 的"阶段7 才是行为级步骤层"半句 → 范围声明/命名/进度/关键要求去"流程" →
    文件头变更记录同步
  - 验收：`grep -n "阶段8\|共 8 条\|第8条"` 0 命中；`grep -n "流程"` 仅剩与业务语义无关的表述

## Phase 3：前端

- [x] **T004** 删组件与页签
  - 删 `components/Design/ProcessTable.tsx`；`DesignContent.tsx` 去 import 与渲染；`app/design/[id]/page.tsx` 去 tab
  - `api/design.ts` 删 `ProcessStep`/`Process` 与 4 个 API 函数，文件头注释去"流程"
  - `api/ontologies.ts` 去 `Process` 与 `processes` 字段

- [x] **T005** 标签与测试常量
  - `utils/yaml-segments.ts` 去 `processes: '流程'`；`yaml-segments.test.ts` 断言 10 → 9
  - `OntologyDeployer.tsx` 统计标签去 `processes`
  - `mcp-publish/catalog.ts` 文案去"流程"
  - `ontology-graph-model.test.ts` fixture 去 `processes: []`

## Phase 4：MCP 与数据

- [x] **T006** MCP 工具删除
  - `ontology-query-mcp/server.py`：删 `listOntoProcesses` 工具定义、分发分支、docstring 提及
  - `tests/test_server.py`：工具集合与 schema 断言同步

- [x] **T007** 存量数据与契约
  - 4 个本体 yaml（含 2 个历史版本、3 个空段）删 `processes:` 整段；v1.1 metadata 的 `processes: 0` 快照键一并删
  - `specs/contracts/ontology-yaml.md`：删流程校验章节、title 快照枚举去 `processes[]`
  - `services/ontology_refs.py`、`services/skill_render.py` 注释不再提及"流程"，避免误导

## Phase 5：回归

- [x] **T008** 回归与镜像
  - core `pytest -q`、`ontology-query-mcp` pytest、前端用例、`tsc --noEmit`
  - `git grep` 复核：代码路径 0 命中
  - 重建 `optonto-core-backend` 与 `ontology-query-mcp` 镜像并确认启动

## 完成标准

- [x] 代码路径不再有 `ProcessItem` / `ProcessStep` / `processes` / `validate_process` / `listOntoProcesses`
- [x] 模板与本体 yaml 的 `processes:` 0 命中
- [x] 提示词阶段编号自洽（无"阶段8"残留）
- [x] 三套测试全绿，镜像已重建

## 执行记录（2026-12-10）

| 项 | 结果 |
|---|---|
| core-backend `pytest -q` | 696 passed |
| ontology-query-mcp `pytest tests -q` | 15 passed（需 `mcp<2`：requirements 已钉；本机全局 mcp 2.3.0 缺低层装饰器，故在隔离 venv 中执行） |
| frontend `vitest run` | 50 files / 620 tests passed |
| frontend `tsc --noEmit` | 仍有 45 处 `TS2322`（`ontologyId={1}` 等数值断言 vs `string` prop），集中在 `DataEngineTable/MCPPublish/RelationTable/ConceptTable/DeployedVersionBadge` 的**存量测试**，与 015 无关 |
| `git grep` 复核 | core-backend / frontend / ontology-query-mcp / .data 中 `ProcessItem`、`ProcessStep`、`validate_process`、`listOntoProcesses`、`getProcesses`、`ProcessTable`、`processes` 均 0 命中 |
| 镜像重建 | `docker compose build optonto-core-backend optonto-ontology-query-mcp` 成功；`up -d --no-deps` 两容器 Started |
| 启动验证 | core `/health` → `{"status":"ok"}`；`GET /api/ontologies/1/processes` → 404；镜像内 `_list_tools()` = 7 个工具（无 `listOntoProcesses`） |
