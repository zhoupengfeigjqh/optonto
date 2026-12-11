# Specification Quality Checklist: 数据库接口（按表生成 MCP 工具）

**Purpose**: Validate specification completeness and quality before proceeding to planning
**Created**: 2026-12-06
**Feature**: [spec.md](../spec.md)

## Content Quality

- [x] No implementation details (languages, frameworks, APIs)
- [x] Focused on user value and business needs
- [x] Written for non-technical stakeholders
- [x] All mandatory sections completed

## Requirement Completeness

- [x] No [NEEDS CLARIFICATION] markers remain
- [x] Requirements are testable and unambiguous
- [x] Success criteria are measurable
- [x] Success criteria are technology-agnostic (no implementation details)
- [x] All acceptance scenarios are defined
- [x] Edge cases are identified
- [x] Scope is clearly bounded
- [x] Dependencies and assumptions identified

## Feature Readiness

- [x] All functional requirements have clear acceptance criteria
- [x] User stories cover primary flows
- [x] Feature meets measurable outcomes defined in Success Criteria
- [x] No implementation details leak into specification

## Notes

- 用户明确给定的约束（配置落盘 `.data/business_interfaces/interfaces.yaml`、business-mcp 重启生效、Java 下线、
  仅内部开发使用）视为需求输入，不算实现细节泄漏。
- 「无主键禁改删」「视图只查」「写操作二次确认」「连接级联」均已在 FR 与 Edge Cases 中成对给出，
  可直接转成测试用例。
- 写操作返回形状（`create` 回读、`update/delete` 返回 `affected_rows`）在 `plan.md` D5 定稿，
  spec 中以可验证的行为描述表达（SC-004），不出现字段级实现。
- 待澄清项 0 个：schema 快照策略、工具名可改、空清单启动、存量迁移方式均已在 `plan.md` 决策与
  `spec.md` Assumptions 中给出默认取值；自定义 SQL 的三项遗留已补齐——探测示例值（FR-027）、
  探测超时 10s（FR-027）、工具名默认 `query_custom`（US5-7）。
- 自定义 SQL 的边界已成对给出：FR-022~FR-030（模式/白名单/只读/参数/探测/上限/AI/开关）与 Edge Cases
  （多语句、注释绕过、CTE/UNION、伪参数、探测失败、危险函数、大结果集）一一对应，可直接转安全用例集。
- AI 生成明确“只填编辑器、不自动保存、必须过同一校验管线”，并有未配置模型/超时/校验失败的验收，
  不依赖模型可用性即可交付手写路径。
- 契约端点与 FR 已对齐：`summary`（FR-009 一次汇总计数）、`regenerate`（FR-021）、`missing_tables`（US4）、
  `create` 返回口径（FR-003 按 `select` 是否为空分支）均已在 `contracts/` 登记。
- 测试组织沿用 core `tests/` 平行树与 business-mcp pytest（plan D14 存量偏差声明），
  新增端点均需 service 单测 + `fastapi.testclient` 集成测试。
- 若后续需要“接口级权限”或“写操作审计落盘”，应另开特性，不在本规格范围内扩写。
