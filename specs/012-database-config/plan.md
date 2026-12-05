# 实施方案：数据引擎 — 数据库配置

**Branch**: `012-database-config` | **Date**: 2026-12-05 | **Spec**: [spec.md](./spec.md)

**Input**: 功能规格 `specs/012-database-config/spec.md`

## Summary

在「数据引擎」栏目下新增「数据库配置」子页签：以卡片方式管理平台级 MySQL 连接（新建 / 修改 / 删除），新建与修改时通过「测试」做真实连通性验证并列出可选数据库，连接配置落盘 `.data/database/connections.json`；卡片上的「查看表」打开左右分栏弹窗，左侧为表清单，右侧按 Navicat 表设计视图的口径展示字段、索引与建表语句。

**技术路线**：后端按章程三层落地——`routers/database_connections.py`（薄接口层）→ `services/database_connections.py`（校验 / 编排 / 落盘 / 密码投影）→ `repositories/mysql_client.py`（唯一接触 MySQL 驱动的外部集成层）+ `repositories/fs_store.py`（原子落盘）；同步驱动经 `asyncio.to_thread` + `asyncio.wait_for` 获得有界耗时，失败按 errno 分类映射到既有领域异常族。前端沿用既有范式（受控 state + 手工校验 + `message` + `Modal.confirm`，不用 antd `Form`），容器组件保持薄，弹窗 / 卡片 / 纯逻辑下沉到 `components/Design/database-config/`，纯逻辑与展示组件全部配齐同目录单测并登记进 vitest 覆盖率白名单。**零改动既有接口与组件逻辑**，只新增文件 + 6 处既有文件的增量接入。

## Technical Context

**Language/Version**: Python 3.12（容器 `python:3.12-slim`；宿主机 3.13）+ FastAPI 0.115 / Pydantic 2.10（`core-backend`）；TypeScript 5.9 + React 18.3 + Next.js 14.2 App Router（`frontend`）

**Primary Dependencies**: 后端复用既有 `fastapi` / `pydantic` / `mysql-connector-python==9.2.0`（`requirements.txt:12` 已声明，零业务代码）；前端复用 `antd` 5.29（Modal / Select / Input / InputNumber / Button / message / Table）与 `@ant-design/icons`（`PlusOutlined`）

**Storage**: `.data/database/connections.json`（JSON 数组，经 `repositories/fs_store.write_json` 原子替换）；表结构**不落盘、不缓存**，每次实时读目标库元数据

**Testing**: 后端 stdlib `unittest` + `fastapi.testclient.TestClient(raise_server_exceptions=False)`，MySQL 一律 `patch.object` 打桩，落盘用临时目录重定向模块级常量；前端 Vitest 3 + jsdom + @testing-library（co-located `*.test.ts(x)`）

**Target Platform**: 现代浏览器（管理端设计面）+ Linux 容器（core-backend）

**Project Type**: Web 应用（Next.js 前端 + FastAPI 后端），本特性两侧同改

**Performance Goals**: 清单端点（读本地 JSON）P95 < 200ms（章程 V 口径，需实测记录）；含 MySQL 的端点按"外部长耗时集成"处理——显式 10 秒超时上限 + 失败分类降级；表清单单次查询、单表 schema 同连接 3 条语句（无 N+1）。**组件渲染预算**：章程 V 的"单组件首次渲染 ≤100ms"按既有基准声明合规（无昂贵计算，列表过滤与派生一律 `useMemo`，卡片数量 ≤20）；SC-009 的 1.5 秒是**端到端**指标（含网络往返与元数据查询），不作为组件渲染预算。**测量口径**：清单端点用 20 次连续请求取 P95；MySQL 端点记录"点击到结果呈现"的人工观测值（局域网 MySQL，≤3s）与超时上界验证（10s 必出结论）

**Constraints**: 不改任何既有端点契约与组件行为；不改 `frontend/src/api/http.ts`；密码不进响应/日志/前端类型；MySQL 操作只读（不执行任何用户 SQL）；同步驱动不得阻塞事件循环。**章程 V 索引条款不适用**：本特性不建自建数据库表、无自有索引，查询对象是 `information_schema` 系统视图与 `SHOW CREATE TABLE`（无"新增查询须附执行计划"的适用对象）

**Scale/Scope**: 连接数量个位数至 20+（卡片自动换行）；单库表数量按 200 张设计（列表可滚动 + 搜索过滤）；新增后端 4 文件 + 1 测试文件 + 3 处接入，前端 7 文件 + **6** 个测试文件 + 4 处接入（`api/database-connections.ts` 与既有 `api/data-engines.ts` 同口径，不单独单测、不入 coverage include）

## Constitution Check

*GATE: 设计前通过，设计后复检（见文末）。*

| 原则 | 检查结论 | 依据 / 落地方式 |
| :-- | :-- | :-- |
| I. 前端组件化与代码质量 | 通过 | 容器 `DatabaseConfig.tsx` 预计 ~250 行，弹窗/卡片/纯逻辑下沉 `Design/database-config/`（全部 < 500 行）；组件 PascalCase、文件名=组件名；props/状态类型显式声明、**不使用 `any`**；纯逻辑（表单校验 / canSubmit / 表过滤 / 索引聚合）抽成 `.ts` 并 `useMemo` 派生，渲染路径无昂贵计算 |
| II. 后端分层架构与代码质量 | 通过 | 严格三层：`routers` 不 import `repositories`；`services` 不 import fastapi；MySQL 驱动只在 `repositories/mysql_client.py`；跨模块只用公开符号（复用 `entity_crud.ensure_unique` / `find_index`、`fs_store.read_json` / `write_json`）；单文件均 < 500 行；新模型放独立 `schemas/database.py`（既有 `schemas/__init__.py` 已 33KB 超限，不再堆叠） |
| III. 测试强制覆盖（不可协商） | 通过（需执行） | 后端：每个端点集成测试覆盖正常/异常/边界；MySQL 全部打桩（章程 III 要求外部网络 MUST 打桩）；并发创建同名有专门用例。前端：每个新增组件与纯函数同目录同名测试；新模块登记进 `vitest.config.ts` coverage `include`（阈值 80）。**缺口与处理**：后端现状无覆盖率门禁配置，见 Complexity Tracking |
| IV. 无障碍与交互体验 | 通过（需执行） | 左侧表列表用真实 `<button>` + `aria-current`；表单控件补 `aria-label`；「确认」用可见禁用态 + 辅助说明；异步操作全部 loading/成功/失败三态（`confirmLoading` / `loading` / `disabled`），加载中禁重复提交；Modal 自带 Esc 关闭与焦点管理 |
| V. 性能标准 | 通过 | 清单端点登记 P95 口径并实测；MySQL 端点显式 10s 超时（`connection_timeout` + `wait_for` 双保险）并按 errno 分类降级；元数据查询无 N+1；破坏性操作（删除）二次确认 |
| VI. 数据一致性与接口契约 | 通过 | **事务等价实现**：文件存储无数据库事务原语，落盘走 `fs_store` 的「临时文件 + `os.replace`」整体替换——要么整体生效、要么保持原状，不存在部分提交（与"状态变更须事务、禁止部分提交"等价）；并发用进程内 `threading.Lock` 保护读改写（策略与限制见 research D7，含并发用例）；REST 资源化路径 + 正确方法/状态码；业务失败一律抛 `errors.*` 由全局处理器映射，**接口层不 `raise HTTPException`**；错误体沿用 `{code,message,detail}`，前端沿用 `extractErrorMessage`（不新增解析器）；契约文档 `contracts/` 与前端类型同源，**不写无消费者的字段**（响应类型不含 `password`） |
| 技术治理与依赖管控 | 通过 | 运行时零新增依赖（MySQL 驱动已声明）；唯一新增为**开发期** `coverage`（理由、被拒方案见 research D16 与 Complexity Tracking）；跨服务契约单点收口：超时常量只在 `mysql_client.py` 定义一次，错误码只走 `errors.py` |
| 开发工作流与质量门禁 | 通过 | 全部产物中文；spec → plan → tasks → implement；本表逐条声明；合并前需过：前端 `npm run lint` + `npm run test:coverage`、后端 `python -m unittest tests.test_database_connections -v` + 覆盖率命令；契约变更两侧同改（本次为纯新增，无既有契约变更） |
| 测试组织与命名（2026-10-05 补充） | 通过（含存量偏差说明） | 前端严格 co-located 同名测试；**后端沿用现状的 `core-backend/tests/` 平行树**（21 个既有测试文件均如此，治理不追溯存量），命名 `test_database_connections.py`；新增核心逻辑模块全部纳入覆盖率门禁配置 |

**平台差异风险登记**（章程 III）：MySQL 访问全部打桩，测试不出网；落盘路径用临时目录重定向，不触碰真实 `.data`；无时区/编码/容器行为依赖（时间戳统一 `datetime.now(timezone.utc).isoformat()`，JSON 统一 UTF-8 + `ensure_ascii=False`）。**无平台差异风险**。

**存量补测清单结论**：沿用 011 的结论——既有 frontend api / composables 存量补测不在本特性范围，本轮**不发起专项补测**；本特性新增模块的测试与门禁登记在 tasks 阶段完成。

## Project Structure

### Documentation (this feature)

```text
specs/012-database-config/
├── spec.md                          # 已完成（Draft，5 个 US / FR-001~024 / SC-001~009）
├── plan.md                          # 本文件
├── research.md                      # Phase 0（16 项决策，无遗留澄清）
├── data-model.md                    # Phase 1
├── contracts/
│   ├── rest-api.md                  # Phase 1：8 个端点 + 错误码 + 前端类型同源
│   └── table-schema.md              # Phase 1：字段/索引/DDL 展示口径（对齐 Navicat）
├── quickstart.md                    # Phase 1
├── checklists/requirements.md       # 已完成（全项通过）
└── tasks.md                         # 由 /speckit.tasks 生成
```

### Source Code (repository root)

```text
core-backend/
├── config.py                                   # 修改：新增 DATABASE_DIR = DATA_DIR / "database"（含 mkdir）
├── main.py                                     # 修改：include_router(database_connections_router)
├── routers/
│   ├── __init__.py                             # 修改：导出 database_connections_router
│   └── database_connections.py                 # 新增：接口层（8 个端点，薄转发）
├── services/
│   └── database_connections.py                 # 新增：校验 / CRUD / 探测编排 / public_view / 并发锁
├── repositories/
│   └── mysql_client.py                         # 新增：唯一 import mysql.connector 的外部集成层
├── schemas/
│   └── database.py                             # 新增：DatabaseConnection / 请求体 / 响应模型
├── tests/
│   └── test_database_connections.py            # 新增：端点集成 + 业务层 + 并发用例（MySQL 全打桩）
├── requirements-dev.txt                        # 新增：coverage（仅开发期，见 Complexity Tracking）
└── .coveragerc                                 # 新增：include 本特性模块 + fail_under=80

frontend/
├── src/
│   ├── api/
│   │   └── database-connections.ts             # 新增：类型 + 6 个请求函数（响应类型不含 password）
│   ├── app/design/[id]/page.tsx                # 修改：侧栏按钮 + 面包屑分支（3 处）
│   ├── components/Design/
│   │   ├── DesignContent.tsx                   # 修改：新增一条条件渲染
│   │   ├── DatabaseConfig.tsx                  # 新增：容器（列表 / 弹窗开关 / 删除确认）
│   │   └── database-config/
│   │       ├── cards.tsx                       # 新增：ConnectionCard / NewConnectionCard / InfoRow
│   │       ├── ConnectionFormModal.tsx         # 新增：新建与修改共用弹窗
│   │       ├── TablesModal.tsx                 # 新增：左右分栏 + 字段/索引/DDL
│   │       ├── connection-form.ts              # 新增：纯函数（校验 / canSubmit / 参数变更判定）
│   │       ├── table-schema.ts                 # 新增：纯函数（表过滤 / 索引聚合 / 空值展示）
│   │       └── *.test.ts(x)                    # 新增：与上述文件同名同目录的单测
└── vitest.config.ts                            # 修改：coverage include 登记新增模块
```

**Structure Decision**: 沿用既有双端结构与命名约定。后端新增文件全部落在既有三层目录内（`routers/` / `services/` / `repositories/` / `schemas/`），清单常量按既有约定分置（全局目录常量进 `config.py`、领域文件常量进业务层模块）；前端容器放 `components/Design/`、子域放扁平目录 `components/Design/database-config/`（与 `data-engine/`、`mcp-publish/` 一致），展示组件（`.tsx`）与纯逻辑（`.ts`）分离，测试 co-located 同名。**不新建顶层目录、不跨域引用、不改动既有模块内部实现**。

## 关键设计决策（详见 research.md）

1. **MySQL 访问属数据访问层**：`repositories/mysql_client.py` 是唯一 import 驱动之处；service 只做编排，router 只做转发（章程 II）。
2. **探测拆两个入口**：`POST /probe`（未保存参数）与 `POST /{name}/probe`（已保存凭据）——后者是"密码不回传前端"与"修改时可能需要重新选库"两个约束的交集解。
3. **保存时服务端二次验证（按变更范围收窄，2026-12-05 与 FR-018 对齐）**：创建 MUST 验证；更新时**仅当连接参数（`host`/`port`/`username`/`password`/`database`）发生变更才验证**，改完用新参数真实连接并确认目标库存在；**仅改名称不验证**——改名不改变连接有效性，目标库下线时也应允许改名（否则 US3-2 无法通过验收）。
4. **超时双保险**：驱动 `connection_timeout=10s` + 协程侧 `asyncio.wait_for(to_thread(...), 10s)`，超时 504，绝不无限等待。
5. **失败按 errno 分类**：认证失败 / 库不存在 → 400；不可达 → 502；超时 → 504；其它 → 502，message 为可区分中文（FR-021），前端不新增解析器。
6. **表结构口径**：表清单含视图并标注类型；字段取 `information_schema.COLUMNS`、索引取 `STATISTICS` 聚合、DDL 取 `SHOW CREATE TABLE`；标识符走元数据白名单 + 反引号转义（防注入）。
7. **密码只进不出**：`public_view()` 剥离密码，前端类型不声明该字段，异常与日志不含连接参数。
8. **并发**：进程内 `threading.Lock` + 原子替换；并发创建同名时"仅一个成功、其余 400"；并发修改同一连接时**以 `updated_at` 较晚者胜出**（后写者覆盖，不做冲突弹窗）；单进程部署前提与多 worker 升级路径写入计划与 quickstart。
9. **前端零公共设施改动**：不改 `api/http.ts`（超时由后端保证），不改 barrel 也可（组件直接从 `@/api/database-connections` 导入，有 `@/api/mcp` 先例）。
10. **卡片区不分页**：新建卡片恒为第一项（`flex gap-4 flex-wrap`），不接入 `ServiceGrid`。

## Phase 执行结果

- Phase 0 → [research.md](./research.md)（16 项决策，无 NEEDS CLARIFICATION 遗留）
- Phase 1 → [data-model.md](./data-model.md)、[contracts/rest-api.md](./contracts/rest-api.md)、[contracts/table-schema.md](./contracts/table-schema.md)、[quickstart.md](./quickstart.md)

## Constitution Check（设计后复检）

| 原则 | 复检结论 |
| :-- | :-- |
| I 前端组件化 | 通过：容器/弹窗/卡片/纯逻辑四类文件职责互不重叠，行数预算均 < 500；纯逻辑无 React 依赖可独立穷举单测 |
| II 后端分层 | 通过：`contracts/rest-api.md` 的每个端点都能追到 service → repository 的唯一实现；无跨层 import、无下划线私有符号跨模块引用 |
| III 测试 | 通过（待实现执行）：8 个端点 × 正常/异常/边界、并发用例、MySQL 打桩、前端 co-located 测试与 vitest include 登记位置均已明确；后端覆盖率门禁缺口已在 Complexity Tracking 登记处理方案 |
| IV 无障碍 | 通过（待实现执行）：button 列表 + `aria-current`、`aria-label`、可见禁用态、三态反馈、二次确认均在契约与组件划分中落位 |
| V 性能 | 通过：清单端点 P95 口径与实测要求、MySQL 端点 10s 上界与降级、无 N+1、删除二次确认均已定稿 |
| VI 数据一致性与契约 | 通过：原子落盘 + 进程内锁 + REST 语义 + 领域异常映射 + 契约与前端类型同源 + 无死键（响应不含 password） |
| 技术治理与依赖 | 通过：运行时零新增依赖；开发期 `coverage` 的选型理由与被拒方案已记录 |
| 开发工作流 | 通过：全部产物中文，规格未出现需回写的数值变更（超时 10s、端口 3306、系统库剔除均在 spec 已有口径内） |
| 测试组织与命名 | 通过：前端 co-located；后端沿用既有 `tests/` 平行树并显式说明 |

## Complexity Tracking

| Violation | Why Needed | Simpler Alternative Rejected Because |
|-----------|------------|-------------------------------------|
| 后端覆盖率门禁缺失（章程 III 要求核心单元覆盖率 ≥80% 且门禁 MUST 有配置文件与阈值；现状 `core-backend` 无任何覆盖率配置，宿主机亦未安装 coverage/pytest） | 本特性新增 4 个后端模块，必须有可复现的覆盖率证据才能声明符合章程 III | ① 不测覆盖率只写用例——直接违反章程 III；② 引入 `pytest-cov`——需同时把 runner 从 stdlib `unittest` 换成 pytest，与既有 21 个 unittest 文件冲突，改动面远超本特性；③ 用 stdlib `trace`——无法产出分支覆盖率与阈值门禁。**兜底**：若维护者不接受新增开发期依赖，则在 `tasks.md` 按章程 III 允许的方式记录豁免理由与补测期限，并保留"每端点正常/异常/边界三类用例"作为最低交付线 |
| 后端测试未与源文件同目录（章程「测试组织与命名」要求 co-located） | 沿用 `core-backend/tests/` 现状（21 个既有测试文件均如此） | 为本特性单独建 co-located 测试会与既有约定分裂，且后端无构建链路隔离测试产物；章程治理不追溯存量，本次仅新增不迁移 |
