# 实施计划：数据库接口 · 事务接口（`mode: script`，多步原子写）

**Branch**: `016-transactional-interface` | **Date**: 2026-12-13 | **Spec**: [spec.md](./spec.md)

**Input**: Feature specification from `specs/016-transactional-interface/spec.md`

## 摘要

在「新建接口」弹窗中新增与「自定义 SQL 查询」并列且互斥的「使用自定义事务」入口（二者同受连接的
`allow_custom_sql` 开关控制）。事务接口由有序步骤组成（新增/修改/删除，可选守卫查询），**同一连接、同一事务边界**
内顺序执行：全部成功则一次提交，任一步失败（含期望行数不满足）则整体回滚。步骤之间**不传递数据**，
只用调用方统一传入的一份参数（FR-019）。

技术路线走「应用层事务作用域（Unit of Work）」，**零新增依赖**：

- 执行层复用 `business-mcp` 既有的 `mysql-connector-python`，把 `autocommit=True` 的连接改造成显式事务（新增 `tx_exec.py`，不动现有 `custom`/表模式行为）；
- 执行原语收口：异常分类与命名参数绑定抽到 `business-mcp/sql_common.py`，`sql_exec` 与 `tx_exec` 共用一份实现（章程 II「禁止跨模块引用 `_` 私有符号」+ 技术治理「契约单点收口」）；
- 校验层复用 `core-backend/services/sql_guard.py` 的 sqlglot 解析与表白名单，新增「多步脚本」判定分支；
- 声明层复用 `interface_schema.params_input_schema` 与 `fs_store` 原子写；
- 前端复用 `antd` 表单能力，新增独立编辑器组件；入口互斥与载荷组装抽成独立组件/纯函数，避免弹窗继续膨胀（现 461 行）。

## 技术上下文

**Language/Version**: Python 3.12（core-backend、business-mcp）；TypeScript 5 + Next.js 14 App Router（frontend）

**Primary Dependencies**: FastAPI（现有）、`mysql-connector-python>=9.0.0`（business-mcp 已装）、`sqlglot`（现有 SQL 判定）、antd 5 + React 18（现有）。**本功能不新增任何第三方依赖**

**Storage**: `.data/business_interfaces/interfaces.yaml`（声明落盘，`fs_store` 临时文件 + `os.replace` 原子替换）；业务数据存 MySQL（`mysql.connector` 直连）

**Testing**: core-backend `unittest`（tests/ 平行树）；business-mcp `pytest`；frontend `Vitest + jsdom`（组件同目录测试）

**Target Platform**: Linux 容器（docker-compose，core-backend 8001 / business-mcp 8004 / frontend 81）

**Project Type**: web application（前后端 + 独立执行容器）

**Performance Goals**: 5 步事务单次调用 ≤2s（不含调用方网络与排队）；创建接口（含保存与重启）≤3 分钟

**Constraints**:
- 单连接、单库；每步单条语句；禁止 DDL / 多语句 / 存储过程
- 步骤数 ≤20；单语句长度沿用 `MAX_STATEMENT_LEN=20000`
- 总超时 60s（`mcp-shared/timeouts.MCP_CALL_TIMEOUT_S`）；锁等待 5s（会话级 `innodb_lock_wait_timeout`）；单条只读语句 30s（`max_execution_time`，MySQL 仅对只读生效）
- 默认隔离级别沿用 MySQL（REPEATABLE READ），不显式改隔离级别

**Scale/Scope**: 单连接下数十个事务接口；单次事务 ≤20 步；并发以「同一条守卫条件最多一个成功」为验收口径

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

| 原则 | 落地要求 | 本计划如何满足 |
|---|---|---|
| I. 前端组件化与代码质量 | PascalCase、单文件 ≤500 行、props/状态类型显式、禁 `any`、渲染路径无昂贵计算 | 新增 `TransactionScriptEditor.tsx`（<300 行）、`InterfaceModeSelector.tsx`（<120 行）、纯函数 `transaction-script.ts` / `interface-payload.ts`；`CreateInterfacesModal.tsx` 现 461 行，抽出后回落到 ~420 行；步骤派生用 `useMemo`，渲染路径不做深拷贝/排序 |
| II. 后端分层 | routers→services→repositories；接口层不直连 repositories；业务失败抛 `errors.DomainError`；**模块间不得引用 `_` 私有符号**；单文件 ≤500 行 | 校验与声明构建放 `core-backend/services/transaction_script.py`，路由只接收与转发；执行放 `business-mcp/tx_exec.py`；异常分类/参数绑定等共用原语抽到 `sql_common.py` 公开 API，`tx_exec` 与 `sql_exec` 互不引用私有名 |
| III. 测试强制覆盖 | 每端点集成测试（正常/异常/边界）、每个组件单测、核心覆盖率 ≥80%、外部依赖打桩、新模块登记 include | 后端：新增 3 个测试文件（`test_sql_common` / `test_transaction_script` / `test_tx_exec`）+ 5 个既有文件补充（sql_guard / database_interfaces(_api) / decls / server），覆盖 22 条创建期 400 文案、断言三类失败、六类 `reason`、提交不确定；前端：新增 4 个测试文件（编辑器 / 预检 / 载荷 / 模式选择器）+ 4 个既有文件补充（弹窗 / 卡片 / 连接测试 / 详情）；真 MySQL 集成用例在 business-mcp 容器内跑 |
| IV. 无障碍与交互体验 | 键盘可达、焦点可见、异步三态、不静默等待 | 新建/预览/保存三态；失败在映射页连接测试展示「第 N 步 + 原因 + 已回滚/可重试」；互斥复选框带 `aria-label`、Tab 可达 |
| V. 性能标准 | 前端首渲染 ≤100ms、后端 P95 <200ms、禁 N+1、破坏性操作二次确认 | 事务接口创建属写库操作 → 沿用现有二次确认；执行期为单连接串行步骤，无 N+1；5 步实测预算 ≤2s（quickstart 场景 B 记录） |
| VI. 数据一致性 | 状态变更须事务/原子替换、并发须有控制、错误统一 `{code,message,detail}`、上游失败不得 2xx 掩盖、契约不得写无消费者字段、契约两侧同源同改 | 真事务（commit/rollback）；并发用 `SELECT ... FOR UPDATE` 或 CAS；失败按 `reason` 分类并显式 `rolled_back`；接口失败一律信封、事务开始前不可达才 `isError`；列表 `mode`/`steps`、汇总 `by_mode` 均有前端消费者；REST/落盘/工具三份契约与前端类型同批改 |

**偏差登记**（章程要求「不一致 MUST 显式记录并获得批准」，本节即记录）：

| 偏差 | 涉及条款 | 理由 | 影响面 | 整改计划 / 期限 |
|---|---|---|---|---|
| 平台不提供幂等键 | VI「可重试的写操作 MUST 具备幂等语义」 | 平台级幂等键需要调用方额外契约（键生成/存储/过期），超出本期范围；真实场景已可用业务唯一约束 + `expect_affected` 把重复执行转为 `conflict`/`assert_failed` 并整体回滚 | 调用方超时重试前需自行确认；重复执行会失败而非静默二次写入 | 二期评估幂等键（独立 spec）；期间在契约与界面明示该边界 |
| core 新增测试仍在 `tests/` 平行树 | 「测试组织与命名」co-located 条款 | core-backend 现有 97+ 用例全在 `tests/`，无 co-located 基建（discover/覆盖率配置需整体改造）；013 已同口径声明 | 测试与被测文件不同目录，定位需按命名映射 | 独立 spec 迁移至 co-located 并配置 discover；本次沿用现状并在此登记 |

**批准记录**（2026-12-13，维护者）：

1. 「平台不提供幂等键」——**批准**：本期先不做幂等，按上表兜底策略执行；二期以独立 spec 评估幂等键。
2. 「core 新增测试仍在 `tests/` 平行树」——**批准**：本次沿用现状并豁免，迁移到 co-located 由独立 spec 承担。

**Gate 结论**：I–V 全部通过；VI 的幂等条款与测试目录条款已按上表**显式登记并获批准**，
其余无违规项，可进入 `/speckit.implement`。

## 项目结构

### 文档（本功能）

```text
specs/016-transactional-interface/
├── plan.md              # 本文件
├── research.md          # Phase 0：技术决策与取舍
├── data-model.md        # Phase 1：声明结构 / 执行结果 / 校验矩阵
├── quickstart.md        # Phase 1：可执行验证场景
├── contracts/           # Phase 1：REST / 落盘 / MCP 工具契约
│   ├── rest-api.md
│   ├── interfaces-yaml.md
│   └── tool-contract.md
├── checklists/
│   └── requirements.md
└── tasks.md             # Phase 2：实现任务拆分（59 项，按用户故事分组）
```

### 源码（仓库真实布局）

```text
core-backend/
├── services/
│   ├── database_interfaces.py     # 修改：_assemble 增 script 分支；_project 增 mode/steps；summary 增 by_mode
│   ├── interface_schema.py        # 复用：params_input_schema / source_tables
│   ├── sql_guard.py               # 修改：新增 validate_script_step（既有公开函数不动）
│   └── transaction_script.py      # 新增：步骤校验 / 工具声明构建 / 输出 schema
├── routers/
│   └── database_connections.py    # 复用：创建/预览端点，按 mode 分流
└── tests/                          # 存量偏差（已在本文件「偏差登记」豁免）
    └── test_transaction_script.py # 新增；test_sql_guard / test_database_interfaces(_api) 补充

business-mcp/
├── server.py                      # 修改：分发识别 mode=script → tx_exec
├── sql_common.py                  # 新增：共用原语（Reject / classify_error / bind_named_params / strip_nulls）
├── sql_exec.py                    # 修改：私有原语改为从 sql_common 导入（行为不变）
├── decls.py                       # 修改：_validate_sql 增加 script 分支
├── tx_exec.py                     # 新增：单连接 + 显式事务执行器
└── tests/
    ├── test_sql_common.py         # 新增
    └── test_tx_exec.py            # 新增

frontend/src/
├── api/database-connections.ts    # 修改：OpMode 三值 / ScriptStepInput / DatabaseInterface.mode+steps / by_mode
└── components/Design/
    ├── database-config/
    │   ├── cards.tsx                          # 修改：按 by_mode 追加「事务 s」计数
    │   ├── CreateInterfacesModal.tsx          # 修改：接入模式选择器与 script 分支（抽出后 ~420 行）
    │   ├── InterfaceModeSelector.tsx          # 新增：两个入口 + 互斥（受控，<120 行）
    │   ├── InterfaceModeSelector.test.tsx     # 新增
    │   ├── TransactionScriptEditor.tsx        # 新增：步骤编辑器（<300 行）
    │   ├── TransactionScriptEditor.test.tsx   # 新增
    │   ├── transaction-script.ts              # 新增：预检 / 默认值 / 载荷片段
    │   ├── transaction-script.test.ts         # 新增
    │   ├── interface-payload.ts               # 新增：table/custom/script 载荷组装
    │   ├── interface-payload.test.ts          # 新增
    │   ├── InterfacesModal.tsx                # 修改：详情展示 mode/steps
    │   └── interface-schema-view.ts           # 修改：步骤表派生（纯函数，复用既有测试文件）
    └── data-engine/
        └── ConnectTestModal.tsx               # 修改：失败展示 reason / 已回滚 / 可重试

specs/contracts/mcp-tools.md                    # 修改：§1.1 登记 sql.mode = script
```

**Structure Decision**：沿用现有「前后端 + 独立执行容器」布局。事务接口属于「数据库接口配置」这一既有领域，
因此不新建服务、不新建存储文件；只在 `database_interfaces` 的声明中新增一个 `mode`，执行侧新增与
`sql_exec.py` 平级的 `tx_exec.py`，并把两者共用的原语上提到 `sql_common.py`——执行器之间不互相依赖，
共用能力单点收口。

## 轻量化决策（口径可核对：零新增依赖 / 容器 / 存储 / 端点）

| 决策 | 说明 |
|---|---|
| 零新增依赖 | 事务用 `mysql-connector-python` 原生 `autocommit=False` + `commit/rollback`，不引入 SQLAlchemy/Alembic/事务框架 |
| 不加新容器 | 执行放在既有 `business-mcp`（它是唯一持有业务库连接与凭据的进程） |
| 不加新存储 | 声明落在既有 `interfaces.yaml`，读写走既有 `fs_store` 原子替换 |
| 不加新端点 | 列表/汇总只追加可空字段（`mode`/`steps`/`by_mode`），不新建详情端点 |
| 不做表达式引擎 | 步骤只保留「语句 + 期望行数」，不支持步骤间变量（FR-019） |
| 不做探测改造 | 事务接口输出列要求手工声明或按输出步骤类型取默认，不复用 `LIMIT 0` 探测（多步场景下探测会执行写语句） |
| 复用既有契约 | 输入参数用 `params_input_schema`；结果仍走 MCP 统一信封 |
| 共用原语单点收口 | 异常分类与参数绑定上提到 `sql_common.py`，两个执行器共用一份实现（避免复制漂移） |

## 分阶段实施

### Phase 0：研究（research.md）
已明确 14 项决策：事务实现方式、声明形态、并发守卫、断言机制（写/守卫的期望行数**均必填**）、错误分类
（含 `connection_lost` 与「提交结果不确定」）、超时分层、输出选择、执行原语收口、列表/汇总出口、
入口开关、幂等豁免、测试目录偏差；另含 3 项「为什么不用」的对比（存储过程、Saga、ORM 事务管理器）。

### Phase 1：设计（data-model.md / contracts / quickstart.md）
- 落盘结构：`sql.mode = "script"`、`sql.steps[]`、`sql.output_step`、`sql.params[]`
- 运行期执行结果：`{success, data:{steps:[…], result}, error:{reason, step, rolled_back, retryable, code, message}}`
- 校验矩阵：创建期 / 加载期 / 执行前 / 执行中四层各自的拒绝点
- 列表与汇总口径：`mode` / `steps` / `by_mode`（事务接口不计入「查」）
- 验证场景：成功提交、第 3 步失败回滚、守卫不满足、并发争抢、DDL 拒绝、**20 组失败场景矩阵**

## 复杂度追踪

> 无额外技术复杂度；两条章程偏差（幂等键缺失、core 测试目录）已在 Constitution Check 的「偏差登记」中
> 记录理由、影响面与整改计划，不构成新的实现复杂度。

| 违规 | 为何需要 | 更简单的替代为何不可行 |
|------|----------|------------------------|
| 无（偏差见「偏差登记」） | — | — |
