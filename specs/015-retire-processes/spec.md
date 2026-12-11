# Feature Specification: 退役本体「流程（processes）」建模维度

**Feature Branch**: `015-retire-processes`
**Created**: 2026-12-10
**Status**: Implemented
**Input**: 用户确认：流程不在建模范围内，**存量内容全部删除、不留任何内容**；MCP 工具 `listOntoProcesses` 一并删除；
历史 spec 原样保留，仅在本文记录"已退役"。

---

## 背景

流程（`processes`）是 2026-10 引入的建模维度，用于"行为级步骤编排"。当前判断：它不在目标建模范围内，
且与技能输出（四节：关系五元组 / 行为 / 函数 / 规则）无交集——技能早已明确不渲染业务流程。

保留它的成本：一套 CRUD 路由、一套前端表格与页签、需求分析提示词的一整节（阶段7）、生成提示词的
一级节白名单、yaml 模板的示例段、一个 MCP 工具，以及 6 处需要同步的"节清单"常量。

## 目标

1. 数据模型、接口、前端、提示词、模板、MCP 工具中**不再存在**流程维度。
2. 存量 yaml（含历史版本）中的 `processes:` 段**全部删除**。
3. 需求分析提示词的阶段编号在删除后保持自洽（不得出现"等一个不存在的阶段"）。

## 非目标

- 不改历史 spec（`specs/003`、`006`、`010` 等）中的记录——它们是历史事实。
- 不改技能渲染四节结构（已明确不含业务流程，`014` 已定）。
- 不引入"流程"的替代概念（如 pipeline / 编排），本期是纯删除。

## 关键约束

- **数据不可逆**：`OntologyData` 用 Pydantic 默认 `extra='ignore'`，旧 yaml 的 `processes:` 不报错但会被
  保存动作物理抹掉。用户已确认"全部删、不留任何内容"，因此不保留备份文件，但**删除前需确认三个文件的
  流程段行号**，避免误删相邻节。
- **模板即契约**：`.data/templates/onto_template.yaml` 是 `template_sections()` 与 `slice_yaml_sections`
  的动态来源，也是前端"AI 生成范围"勾选项来源。模板段与提示词白名单必须同批删除，否则仍会产出流程。
- **编号自洽**：需求分析删阶段7 后，阶段8→阶段7、"共 8 条"→"共 7 条"、第 7/8 条表格重排、
  阶段1 那句"阶段7 才是行为级步骤层"删除。
- **对外契约**：`listOntoProcesses` 工具名消失属破坏性变更，用户已确认接受。

## 验收标准

1. `git grep -n "ProcessItem\|ProcessStep\|processes\|validate_process" -- core-backend frontend ontology-query-mcp`
   仅剩历史 spec 中的说明性文字，代码路径 0 命中。
2. `.data/templates/onto_template.yaml` 与 4 个本体 yaml 中 `processes:` 0 命中。
3. `template_sections()` 返回的节数由 11 降为 10 前的实际口径一致（`EXPECTED_SECTIONS` 同步），
   契约测试全绿。
4. 前端页签无"流程"，`KEY_LABELS` 键数 9，`ProcessTable.tsx` 已删且无残留 import。
5. `ontology-query-mcp` 工具清单无 `listOntoProcesses`，其测试全绿。
6. core 全量单测、前端相关单测、MCP 单测全绿；core-backend 与 ontology-query-mcp 镜像重建后可用。
