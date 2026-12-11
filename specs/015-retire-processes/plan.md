# Implementation Plan: 退役本体「流程（processes）」

**Spec**: `specs/015-retire-processes/spec.md`
**Date**: 2026-12-10

## Constitution Check

| 原则 | 说明 | 结论 |
|---|---|---|
| II 分层与代码质量 | 删除 `routers/processes.py`（整层）、`services/validators.validate_process`；不新增抽象 | PASS |
| III 测试强制覆盖 | 同步修改受影响断言（模板节清单、refs fixture、MCP 工具集合），不留下失效测试 | PASS |
| VI 契约单点收口 | 契约文档 `specs/contracts/ontology-yaml.md` 同批删除流程章节 | PASS |
| 其余原则 | 不涉及前端新组件、不新增依赖、无性能敏感路径 | PASS |

## 删除清单（按依赖顺序）

### 1. 数据模型与校验（core-backend）

| 文件 | 动作 |
|---|---|
| `schemas/__init__.py` | 删 `ProcessStep`(495-506)、`ProcessItem`(509-514)、`OntologyData.processes`(626) |
| `services/validators.py` | 删 `ProcessItem` import(23)、`validate_process`(410-422) |

### 2. 接口层

| 文件 | 动作 |
|---|---|
| `routers/processes.py` | 整文件删除 |
| `routers/__init__.py:8` | 删 import |
| `main.py:22,64` | 删 import 与 `include_router` |
| `routers/deploy.py:45` | `_MERGE_SECTIONS` 去 `"processes"`（六处 stats 自动跟随） |
| `routers/chat.py:382,414` | 删空节 pop 键与生成统计行 |
| `services/context_compactor.py:56` | `_DIGEST_KEYS_BY_NAME` 去 `"processes"` |

### 3. 提示词与模板（必须同批）

| 文件 | 动作 |
|---|---|
| `prompts/analysis.py` | 删「阶段7：业务流程确认」整节(266-278)；阶段8→阶段7 并去掉对阶段7 的进入条件；"共 8 条"→"共 7 条"；删「第7条 业务流程总表」与其填写要求；第8条→第7条；删阶段1 中"阶段7 才是行为级步骤层"半句(97)；范围声明(38)、命名唯一性(24)、进度示例(67)、关键要求(313) 去"流程"；文件头变更记录(10) 同步 |
| `prompts/ontology_generate.py:72` | 一级节枚举去 `processes` |
| `.data/templates/onto_template.yaml:333-342` | 删 `processes:` 示例段 |

### 4. 前端

| 文件 | 动作 |
|---|---|
| `components/Design/ProcessTable.tsx` | 整文件删除 |
| `components/Design/DesignContent.tsx:20,65` | 删 import 与渲染 |
| `app/design/[id]/page.tsx:24-28` | 删 `processes` tab |
| `api/design.ts:317-344` + 文件头 | 删 `ProcessStep`/`Process` 与 4 个 API 函数，注释去"流程" |
| `api/ontologies.ts:3,26` | 删 `Process` 类型引用与 `processes` 字段 |
| `utils/yaml-segments.ts:21` | 删 `processes: '流程'` |
| `utils/yaml-segments.test.ts:65` | 断言 10 → 9 |
| `components/Design/OntologyDeployer.tsx:23-26` | 删 `processes: '流程'` 统计标签 |
| `components/Design/mcp-publish/catalog.ts:64` | 文案去"流程" |
| `components/View/ontology-graph-model.test.ts:19` | fixture 去 `processes: []` |

### 5. MCP

| 文件 | 动作 |
|---|---|
| `ontology-query-mcp/server.py:3-4,81-84,221-223` | 删工具定义、分发分支、docstring 提及 |
| `ontology-query-mcp/tests/test_server.py:32-34,84-87` | 工具集合与 schema 断言去 `listOntoProcesses` |

### 6. 存量数据与契约

| 对象 | 动作 |
|---|---|
| `.data/onto_market/生产调度/原材料采购和库存/ontology.yaml:1068-1090` | 删 `processes:` 整段（1 条） |
| `.../ontology_versions/v1.0/ontology.yaml:1051-1072` | 删整段（1 条） |
| `.../ontology_versions/v1.1/ontology.yaml:930-985` | 删整段（3 条）；metadata 里 `processes: 0` 快照键一并删 |
| `订单排程`/`货品BOM及工艺`/`资源（人员和设备）` 的 `processes: []` | 删空段 |
| `specs/contracts/ontology-yaml.md:217-218,348` | 删流程校验章节、title 快照枚举去 `processes[]` |
| `services/ontology_refs.py:5-6`、`services/skill_render.py:10-11` | 注释里的"流程"改为不再提及（避免误导后续维护者） |

## 风险与处置

| 风险 | 处置 |
|---|---|
| 删 schema 前未同步调用点 → `AttributeError` | 按上表顺序推进；`deploy.py` 的 `getattr` 无默认值，必须同批去掉 `processes` |
| 提示词编号漏改 → 模型等不存在的阶段 | 逐条对照 plan 第 3 节清单核查；改完 grep "阶段8" / "共 8 条" / "第8条" 确认 0 命中 |
| 前端删 tab 但留 import → 构建失败 | 同一批内删除组件文件与 import |
| 旧 yaml 段误删相邻节 | 删除时以 `processes:` 起、到下一个顶格 `key:` 前为止；删完重新 `load_ontology_data` 校验条数不变（除流程） |
| MCP 工具名消失 | 用户已确认；在 `catalog.ts` 文案同步，不再对外宣称流程清单 |

## 验证

```powershell
cd core-backend; python -m pytest -q
cd ../ontology-query-mcp; python -m pytest -q
cd ../frontend; npx vitest run src/utils/yaml-segments.test.ts src/components/View/ontology-graph-model.test.ts --reporter=dot
cd ..; git grep -n "ProcessItem\|ProcessStep\|validate_process\|listOntoProcesses" -- core-backend frontend ontology-query-mcp .data
```
