# Implementation Plan: 数据库接口（按表生成 MCP 工具）

**Branch**: `013-database-interfaces` | **Date**: 2026-12-06 | **Spec**: [spec.md](./spec.md)

**Input**: Feature specification from `/specs/013-database-interfaces/spec.md`

## Summary

在「数据库配置」页新增「创建接口」：管理员选表 + 选操作（增删改查）+ 逐操作确认参数，
由 core 根据表结构生成 MCP 工具声明（含 `inputSchema` / `outputSchema`），写入
`.data/business_interfaces/interfaces.yaml`，重启 business-mcp 后经 `tools/list` 暴露；
同时提供「查看接口」管理弹窗。business-mcp 从 REST 适配器改为数据库适配器，
`tools.yaml` 与 `business-backend` 下线。

技术要点：schema 在 core 生成（唯一实现），business-mcp 只消费；接口以连接名引用连接，
运行时从 `connections.json` 取参数；生成/删除后重启并轮询 `/health` 判定就绪。

## Technical Context

**Language/Version**: Python 3.12（core / business-mcp）、TypeScript 5 + React 18（frontend）

**Primary Dependencies**: FastAPI + Pydantic（core）、MCP Python SDK（business-mcp）、
`mysql-connector-python`（business-mcp 新增）、`sqlglot`（core 新增，自定义 SQL 解析）、
`langchain-openai`（core 既有，NL→SQL）、antd 5 + Tailwind（frontend）

**Storage**: MySQL（业务库）；文件存储 `.data/database/connections.json`（既有）、
`.data/business_interfaces/interfaces.yaml`（新增）

**Testing**: core 用 stdlib `unittest`（`tests/` 平行树）；business-mcp 用 `pytest`；
前端用 Vitest + jsdom + Testing Library

**Target Platform**: Docker Compose（Linux 容器，`optonto-net` 内网）

**Project Type**: Web application（多服务：core-backend / business-mcp / frontend）

**Performance Goals**: 接口生成 ≤3s；重启就绪 ≤20s；查询单次 ≤500 行；映射页探询沿用现有 60s 调用上限

**Constraints**: 章程 II 分层（router → service → repository）；core 不执行用户 SQL；
文件写入原子替换；标识符白名单 + 值参数化；单文件 ≤500 行

**Scale/Scope**: 单库（`onto_material`，6 张表）起步，接口数量预期 <50；单管理员操作

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

| 原则 | 检查结论 |
|---|---|
| I 前端组件化与代码质量 | 新增 2 个弹窗组件（InterfacesModal / CreateInterfacesModal）+ 自定义 SQL 子组件（SqlQueryEditor，含编辑器/参数表/生成入口），主弹窗不得超 500 行；props 显式类型，禁 `any`；卡片仅加展示字段与回调 |
| II 后端分层架构 | router 只转发；生成/校验/落盘在 `services/database_interfaces.py`；文件 I/O 只经 `fs_store`；core 不执行用户 SQL（执行在 business-mcp）；不跨模块引用下划线私有符号 |
| III 测试强制覆盖 | core 新增 service 单测 + **端点集成测试**（`fastapi.testclient`，正常/异常/边界）；**SQL 守卫恶意用例集**（多语句/DML/DDL/白名单外/注释绕过/文件读写/睡眠函数）逐条断言拒绝；business-mcp 新增 decls + SQL 拼装与错误分支测试；LLM 调用打桩（不真实请求）；前端组件单测并登记覆盖率白名单；外部依赖（docker、MySQL、模型）打桩；无占位测试。**偏差声明（D14）**：core 沿用存量 `tests/` 平行树与 `test_<模块>.py` 命名（章程 2026-10-05 co-located 条款的存量偏差，新特性沿用现状并显式记录）；business-mcp 沿用 pytest `tests/` 目录 |
| IV 无障碍与交互体验 | 弹窗具备加载/成功/失败三态；危险操作二次确认；表单受控 + 手工校验早退 + `message.warning`；按钮 `disabled`/`loading` 明确 |
| V 性能标准 | 生成 ≤3s；查询行数上限 500；重启就绪 20s 超时；单次表结构读取，无 N+1；自定义 SQL 探测用 `LIMIT 0`、执行超时 60s、结果上限 500；破坏性操作二次确认 |
| VI 数据一致性与契约 | 统一错误体 `{code,message,detail}`；业务失败抛 `errors.DomainError` 子类（D15）；`fs_store` 原子替换；REST 契约与前端类型同源同改；`outputSchema` 不写无消费者字段；写操作单语句执行（跨语句事务不在本期） |

**结论**：无新增违反项；D14 为章程 III co-located 条款的**存量偏差**显式声明（章程治理不追溯存量），无需 Complexity Tracking。

## Project Structure

### Documentation (this feature)

```text
specs/013-database-interfaces/
├── spec.md              # 功能规范
├── plan.md              # 本文件
├── research.md          # Phase 0：决策研究（D1..D20）
├── data-model.md        # Phase 1：接口定义实体与校验规则
├── quickstart.md        # Phase 1：端到端验证步骤
├── contracts/
│   ├── rest-api.md      # core REST 契约（接口定义 + 重启）
│   └── interfaces-yaml.md # business-mcp 声明文件契约
├── checklists/
│   └── requirements.md  # 需求质量检查清单
└── tasks.md             # Phase 2：任务分解
```

### Source Code (repository root)

```text
core-backend/
├── services/
│   ├── database_interfaces.py     # 新增：生成 / 校验 / 落盘 / 级联 / 预览
│   ├── sql_guard.py               # 新增：自定义 SQL 解析、白名单、只读与参数提取
│   ├── sql_generate.py            # 新增：NL→SQL（LLM 调用 + 校验回喂）
│   ├── mcp_lifecycle.py           # 新增：容器重启 + /health 就绪轮询
│   └── database_connections.py    # 复用：连接清单与表结构读取
├── prompts/
│   └── sql_generate.py            # 新增：system prompt（所选表 schema）
├── routers/
│   ├── database_connections.py    # 加 9 个端点（list/preview/create/delete/summary/regenerate/validate-sql/probe-sql/generate-sql）
│   └── mcp_ctl.py                 # 加 restart 端点
└── tests/
    ├── test_database_interfaces.py     # 新增：生成规则 / 边界 / 级联 / 文件容错
    ├── test_database_interfaces_api.py # 新增：9 个端点集成测试（TestClient）
    ├── test_sql_guard.py               # 新增：解析 / 白名单 / 只读 / 参数提取（恶意用例集）
    ├── test_mcp_lifecycle.py           # 新增：重启与就绪轮询
    └── test_mcp_service_naming.py      # 补 restart 断言

business-mcp/
├── decls.py                       # 重写：单文件加载 + sql 分支校验 + 允许空（REST/custom 双轨）
├── server.py                      # 改造：新增 SQL 执行；双轨期保留 REST 分支，T068 删除
├── requirements.txt               # + mysql-connector-python；双轨期保留 httpx，T068 删除
├── Dockerfile                     # 双轨期保留 COPY config；T068 删除
├── config/tools.yaml              # 双轨期保留（存量映射依赖）；T068 删除
└── tests/
    ├── test_decls.py              # 重写（含 custom 结构校验）
    ├── test_sql_exec.py           # 新增（单表四类）
    └── test_custom_sql.py         # 新增（custom 绑定/重复参数/LIMIT 包裹）

frontend/
├── src/api/database-connections.ts
├── src/components/Design/
│   ├── DatabaseConfig.tsx
│   └── database-config/
│       ├── cards.tsx
│       ├── InterfacesModal.tsx         # 新增
│       ├── CreateInterfacesModal.tsx   # 新增
│       ├── SqlQueryEditor.tsx          # 新增：自定义 SQL 模式（编辑器/参数表/校验/探测/生成）
│       ├── InterfacesModal.test.tsx
│       ├── CreateInterfacesModal.test.tsx
│       └── SqlQueryEditor.test.tsx     # 新增
└── vitest.config.ts               # 覆盖率 include 登记

docker-compose.yml                 # 删 business-backend；business-mcp 加挂载
business-backend/                  # 删除（或归档到 reference/）
```

**Structure Decision**：沿用仓库现有“多服务 + 平台级配置文件”结构。生成逻辑放在 core
（设计面，唯一 schema 权威）；执行放在 business-mcp（运行面，唯一 SQL 落点）；
两者通过挂载的 YAML 文件解耦，不引入新服务、不新增数据库表。

## Phase 0：研究结论（详见 research.md）

| 编号 | 决策 |
| :-- | :-- |
| D1 | business-mcp 只读 `.data/business_interfaces/interfaces.yaml`；`tools.yaml` 与 REST 分支在迁移验证后（T068）删除，此前双轨并存 |
| D2 | 配置经 compose 只读挂载 `./.data:/app/.data`，路径由 `BUSINESS_CONFIG_DIR` 指定 |
| D3 | schema 在 core 生成（唯一实现），business-mcp 只消费 |
| D4 | schema 为生成时快照，表结构变更走「重新生成」，不在 `tools/list` 实时查库 |
| D5 | 写操作返回：`create` 回读 `data.result`；`update`/`delete` 返回 `data.affected_rows` |
| D6 | 新增 `POST /api/mcp/{service}/restart`，重启后轮询 `/health`（20s） |
| D7 | 接口文件缺失或为空时正常启动（空工具清单） |
| D8 | 接口以 `connection` 名引用连接，运行时读取 `connections.json` |
| D9 | 工具名默认 `op_<table>`，允许创建时修改（兼容存量映射） |
| D10 | 前端在「数据库配置」页内完成创建/查看，不新增页签 |
| D11 | 生成服务复用 `database_connections` 的连表能力，不直连 MySQL |
| D12 | business-mcp 用 `mysql-connector-python` + `asyncio.to_thread` + 60s 超时 |
| D13 | 删除 `business-backend`、`BUSINESS_API_BASE`、`httpx` 依赖与相关 compose 段（T068，迁移验证后执行） |
| D14 | 测试组织沿用存量：core `tests/` 平行树 + `test_<模块>.py`；business-mcp `tests/` + pytest。属章程 III co-located 条款的存量偏差，显式记录、不在本特性内改造 | 一次性迁移全部存量测试超出本特性范围；新代码若改用 co-located 会与同目录其他模块不一致 |
| D15 | 异常映射集中到 `errors.DomainError` 子类：参数非法 `InvalidInputError`(400)、连接/表/工具不存在 `NotFoundError`(404)、同名冲突 `ConflictError`(409)、重启失败 `ServiceUnavailableError`(502)、就绪超时 `UpstreamTimeoutError`(504)；接口层不抛 `HTTPException` | 章程 VI 要求统一领域异常；避免再现「router 自造状态码」的存量问题 |
| D16 | 「重新生成」与「创建」共用 `build_tools`，区别仅在保留 `name`/`title` 与 `created_at`；单独端点便于前端语义化调用与测试 | 复用 create + overwrite 也能实现，但调用方需先读列表拿工具名，多一次往返且易误覆盖其他接口 |
| D17 | 自定义 SQL 引入 **`sqlglot`**（MySQL 方言）做解析：判定语句类型、提取 FROM/JOIN 表、提取命名参数、判断是否多语句；版本锁定为 `sqlglot>=25,<26`，实施时确定小版本 | 正则会漏注释绕过与 CTE/UNION；`sqlparse` 只分词、拿不准表名。`sqlglot` 纯 Python、无 C 依赖、可锁定版本；影响：core 镜像体积略增 |
| D18 | 参数语法 `:name`；校验时转成驱动占位符并保序绑定；禁止字符串拼接与字符串常量内的伪参数 | 与 sqlglot 占位符解析天然匹配；`%s` 直接暴露会与 LIKE 的 `%` 冲突，且用户易把值拼进 SQL |
| D19 | `outputSchema` 用「零行探测」：`SELECT * FROM (<SQL>) t LIMIT 0`，读 `cursor.description` 映射类型；失败允许手工声明，但列清单不得为空 | 静态解析拿不到列类型；探测只解析不返回数据，成本可控；`LIMIT 0` 仍会走权限与语法校验，正好复用 |
| D20 | AI 生成（NL→SQL）分两期：P1 先交付手写 + 校验 + 探测，P3 再接入 LLM；生成结果必须过同一校验管线 | 先把手写路径与安全闸做扎实，LLM 只是“填写编辑器”的输入源，不拥有执行权 |

## Phase 1：设计产物

- `data-model.md`：接口定义字段、四类操作的字段约束、连接/接口级联关系、状态与并发。
- `contracts/rest-api.md`：9 个接口端点（list / preview / create / delete / summary / regenerate / validate-sql / probe-sql / generate-sql）+ restart 的请求/响应/错误码。
- `contracts/interfaces-yaml.md`：`interfaces.yaml` 结构、校验规则、示例。
- `quickstart.md`：从建连接到行为执行的 8 步验证脚本与预期结果。

## 实施顺序

1. **core 生成与落盘**（可用单测直接验证文件内容）；
2. **重启能力 + 路由**（curl 可验证端到端生效）；
3. **business-mcp 改造 + `.data` 挂载**（新增 SQL 分支，**保留 REST 分支与 `tools.yaml` 形成双轨**；`/tools` 同时可见旧工具与新接口）；
4. **前端创建/查看**（浏览器走查）+ **US4 重新生成**（表结构变更同步）；
5. **自定义 SQL 查询**（P2：SQL 守卫 + 输出探测 + 编辑器与参数表）；
6. **NL→SQL**（P3：复用第 5 步的校验管线，只把结果填进编辑器）；
7. **存量映射迁移**（按旧工具名生成接口，逐个验证映射）；
8. **下线 Java 并移除双轨**（确认第 7 步全部通过后再做）：删除 `business-backend`、`tools.yaml`、REST 分支与 `httpx`，
   避免映射空窗；
9. **测试与门禁**（覆盖率、quickstart 全量走查、实测记录）。

每步独立可运行；第 8 步之前可随时回退到旧 REST 工具，因此「先建后删」是本计划的强制顺序。

## 依赖与风险

| 风险 | 缓解 |
|---|---|
| 重启失败导致服务不可用 | 先落盘再重启；失败不回滚并返回日志尾部；可手工 `docker restart` |
| 存量映射断裂 | 迁移时用旧工具名生成；双轨并行（旧 REST 工具保留）直到 8 条映射全部验证通过，再于 T068 统一下线 |
| 写操作误删 | 生成二次确认 + description 标注 + 仅内部使用 |
| 表结构漂移 | 详情展示生成时间；提供重新生成；调用失败提示核对表结构 |
| Java 规则丢失 | spec 已确认接受；后续如需规则改为接外部 MCP |
| 凭据扩散 | 仅挂载 `.data` 只读；接受内部开发场景 |
| 自定义 SQL 绕过校验 | sqlglot 解析 + 注释剥离 + 单语句限制；连接级 `allow_custom_sql` 默认关闭；建议只读账号作最后一道 |
| 输出探测拖慢业务库 | `LIMIT 0` 包裹、超时 60s、探测走只读连接；失败即提示手工声明 |
| LLM 幻觉 / 提示注入 | 生成结果必须过与手写相同的校验；失败回喂一次；未经用户确认不落盘；未配置模型时明确报错 |
| sqlglot 解析兼容性 | 解析失败即拒绝，提示“简化 SQL 或手工声明”；版本锁定，不追新 |
