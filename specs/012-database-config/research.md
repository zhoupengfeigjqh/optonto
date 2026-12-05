# Phase 0 研究：数据引擎 — 数据库配置

**Feature**: `012-database-config` | **Date**: 2026-12-05 | **Spec**: [spec.md](./spec.md)

本文只记录**需要决策**的问题与结论；现状事实（文件路径、既有范式）以「已核实事实」一节给出证据，供实现时直接引用。

## 已核实事实（勘察结论，附证据）

| 事实 | 证据 |
| :-- | :-- |
| 后端为 core-backend（FastAPI），严格三层 routers → services → repositories；接口层禁止直连 repositories | `core-backend/repositories/__init__.py:7-13`、`core-backend/routers/common_functions.py:1-5` |
| 业务失败一律抛 `errors.DomainError` 子类，由 `main.py` 全局处理器映射为 `{code,message,detail}` | `core-backend/errors.py:20-91`、`core-backend/main.py:99-140` |
| 落盘唯一原语是 `repositories/fs_store.py`（`read_json`/`write_json` 原子替换，损坏即视为缺失） | `core-backend/repositories/fs_store.py:77-97,214-224` |
| 平台级（无 ontology_id）清单已有同构先例：`.data/common_functions/functions.json`、`.data/mcp_publishes/publishes.json` | `core-backend/services/function_catalog.py:13-27`、`services/mcp_publish_registry.py:58-91` |
| 查重/定位样板已收口为 `ensure_unique` / `find_index`（基于 `getattr(it, field)`，要求条目是对象而非 dict） | `core-backend/services/entity_crud.py:14-32` |
| REST 侧**没有**成功信封（`2026-12-04-unified-envelope.md` 讲的是运行期工具返回信封，与 REST 无关） | `core-backend/routers/mcp_publish.py:18-32` |
| MySQL 驱动已声明但零业务代码；`requirements.txt` 已有 `mysql-connector-python==9.2.0` | `core-backend/requirements.txt:12`；全仓无 `import mysql` |
| 宿主机 Python 3.13（容器 `python:3.12-slim`），`asyncio.to_thread` 可用；宿主机**未安装** mysql-connector / pytest / coverage | `core-backend/Dockerfile:1`；宿主机实测 |
| 前端无 `hooks/` 目录、无 antd `Form`、无 `Popconfirm`/`notification`；范式为受控 state + 手工校验 + `message` + `Modal.confirm` | `frontend/src/components/Design/MCPPublish.tsx:186-214,226-245`、`rule/use-rule-design-generate.ts` |
| 前端 `request` 无超时/AbortController；错误解析单点收口在 `http-error.ts` | `frontend/src/api/http.ts`、`frontend/src/api/http-error.ts` |
| 前端覆盖率门禁是 `vitest.config.ts` 的**显式 include 白名单**（阈值 80），新模块必须登记 | `frontend/vitest.config.ts:36-76` |
| 字体族唯一落点在 `globals.css` 的 `html, body`；配色 token 在 `tailwind.config.ts` | `frontend/src/app/globals.css`、`frontend/tailwind.config.ts` |
| 数据引擎子页签为硬编码按钮 + 面包屑三元链（兜底是「接口映射」）+ `DesignContent` 条件渲染 | `frontend/src/app/design/[id]/page.tsx:260-311,395-410`、`components/Design/DesignContent.tsx:71-83` |
| 后端测试现状：stdlib `unittest` + `TestClient(raise_server_exceptions=False)`，无 conftest/pytest.ini，靠重定向模块级路径常量与 `patch.object` 隔离 | `core-backend/tests/test_error_contract.py:17-38`、`tests/test_mcp_publish.py:173-192`、`tests/test_mcp_probe.py:41-48` |

## 决策

### D1 分层落点：MySQL 访问进 repositories，不进 services

- **Decision**：新增 `repositories/mysql_client.py` 作为**唯一** `import mysql.connector` 的模块（外部集成属数据访问层）；`services/database_connections.py` 负责校验、编排、落盘（经 `fs_store`）与对外投影；`routers/database_connections.py` 只做参数拆解与转发；pydantic 模型放独立模块 `schemas/database.py`。
- **Rationale**：章程 II 把「存储/外部集成」明确划给数据访问层，并禁止接口层直连 repositories。`schemas/__init__.py` 已 33KB（超 500 行上限），新模型独立成文件避免继续膨胀。
- **Alternatives considered**：① 把连接逻辑放 `services`（`services/mcp_publish_containers.py` 把 docker 调用放业务层）——拒绝：那是存量倾向，新代码按章程写；② 复用 `schemas/__init__.py`——拒绝：文件已超限。

### D2 端点形态：连接为平台级资源，探测拆成「未保存 / 已保存」两个入口

- **Decision**：资源路径 `/api/database-connections`（无 ontology_id）。端点：列表、创建、更新、删除、`POST /probe`（用请求体参数探测并列库）、`POST /{name}/probe`（用**已保存凭据**探测并列库）、`GET /{name}/tables`、`GET /{name}/tables/{table}/schema`。
- **Rationale**：`POST /{name}/probe` 是必需的——修改弹窗的密码字段留空（FR-017/FR-023 密码不回传前端），此时用户仍可能需要重新选库（FR-018），前端无法自行提供密码，只能由后端用已保存凭据探测。资源用 `name` 作标识与既有 `mcp_publish` / 公共函数一致，URL 由前端 `encodeURIComponent`。
- **Alternatives considered**：① 只做一个 `/probe`（要求前端总是带密码）——拒绝：与「密码不回传」冲突，修改场景直接不可用；② 用自增 id 作资源标识——拒绝：与既有平台级清单（name 唯一）不一致，且改名语义更绕。

### D3 保存时服务端二次验证，不信任前端"已查询过"

- **Decision**：`POST` 在落盘前用**本次提交的参数**真实连接一次并确认目标 `database` 存在；`PUT` **仅当连接参数（`host`/`port`/`username`/`password`/`database`）发生变更时**才验证，**仅改名称不验证**；验证失败抛领域异常、不落盘。
- **Rationale**：探测与提交之间连接参数可能被改动，落盘不可用配置会让「卡片看起来正常、查看表一直失败」，因此改参数必须复验（FR-011/FR-012 的"可用连接"语义）。而改名不改变连接有效性——若目标库已下线，用户仍应能改名整理清单（FR-018 / US3-2 的"仅改名可直接保存"），在此处强制验证会让该验收场景无法通过。
- **Alternatives considered**：① 仅前端校验后直接落盘——拒绝：会产生静默坏配置（章程 VI「不得掩盖失败」的精神）；② 一律验证（含改名）——拒绝：见上，与 FR-018 冲突且属人为阻断。

### D4 超时：驱动建连超时 + 端点级总时长兜底

- **Decision**：单点常量 `MYSQL_CONNECT_TIMEOUT_S = 10`（`repositories/mysql_client.py`）作为 `connection_timeout`；端点侧再用 `asyncio.wait_for(asyncio.to_thread(...), timeout=MYSQL_OPERATION_TIMEOUT_S)`（同值）兜底，超时抛 `UpstreamTimeoutError`（504）。不依赖驱动层的查询超时参数。
- **Rationale**：FR-022 要求 10 秒上限且不得无限等待；驱动只保证建连阶段有界，查询阶段无统一超时参数，故必须在协程侧兜底。`wait_for` 取消的是等待，线程仍会跑到驱动自身超时——这是可接受的、有界的泄漏，且不会让 HTTP 响应挂住。
- **Alternatives considered**：① 改用异步驱动（aiomysql）——拒绝：新增依赖（章程 VI），且宿主机/容器均未安装；② 只靠 `connection_timeout`——拒绝：查询阶段仍可能长挂。

### D5 同步驱动 + 线程池，不阻塞事件循环

- **Decision**：所有 MySQL 操作在 `asyncio.to_thread` 中执行；`mysql_client` 对外暴露同步函数（便于单测直接调用），由 service 层包线程池。
- **Rationale**：`mysql-connector-python` 是同步阻塞驱动；FastAPI 端点为 async，直接调用会阻塞事件循环。
- **Alternatives considered**：把端点写成 `def`（FastAPI 自动线程池）——拒绝：会与既有 async 端点风格不一致，且无法用 `wait_for` 做超时兜底。

### D6 落盘结构：`.data/database/connections.json`（数组，含密码）

- **Decision**：`config.py` 新增 `DATABASE_DIR = DATA_DIR / "database"`（与 `DEMAND_THREADS_DIR` 同类，import 期 mkdir）；清单文件常量 `CONNECTIONS_FILE = DATABASE_DIR / "connections.json"` 放业务层模块（与 `function_catalog` / `mcp_publish_registry` 一致）。元素为 pydantic `DatabaseConnection`（含 `password`），对外一律经 `public_view()` 剥离密码。
- **Rationale**：两种既有约定并存（全局目录常量在 config、领域私有文件常量在业务层），本特性两者都用且各归其位；密码落盘是 spec 已确认的假设，但**永不出现在响应/日志**（FR-023、SC-007）。
- **Alternatives considered**：每条连接一个文件——拒绝：清单读改写更碎、唯一性校验要扫目录；密码加密存储——拒绝：需引入密钥管理，超出本期范围（spec Assumptions 已列为后续增强）。

### D7 并发：进程内互斥锁 + 原子替换

- **Decision**：业务层用模块级 `threading.Lock` 包住「读清单 → 校验/改 → 写清单」的整段临界区；落盘仍用 `fs_store.write_json` 的临时文件 + `os.replace` 原子替换。
- **Rationale**：章程 VI 要求状态变更原子且并发须有控制。当前部署是单进程（`run.py` 单 uvicorn、`Dockerfile` CMD 单进程、无 workers 配置），进程内锁即可覆盖"两个请求同时创建同名连接"这类竞态；原子替换保证读方不会看到半成品。
- **Alternatives considered**：文件锁（`fcntl`/`msvcrt`）——拒绝：跨平台实现成本高且当前无多进程部署；乐观锁版本号——拒绝：单文件清单 + 单进程下收益为零。
- **已知限制（写入计划与 quickstart）**：若将来改为多 worker 部署，需升级为文件锁或迁移到数据库；本特性在 tasks 中以并发用例覆盖进程内锁。

### D8 表结构口径：对齐 Navicat 的三类信息

- **Decision**：
  - 表清单：`information_schema.TABLES`（`TABLE_NAME` / `TABLE_TYPE` / `TABLE_COMMENT`），**含视图**并标注类型（Navicat 同样区分表与视图）。
  - 字段：`information_schema.COLUMNS`（`COLUMN_NAME`、`DATA_TYPE`、`COLUMN_TYPE`（含长度/精度）、`IS_NULLABLE`、`COLUMN_DEFAULT`、`COLUMN_KEY`、`EXTRA`（识别 `auto_increment`）、`COLUMN_COMMENT`、`ORDINAL_POSITION`）。
  - 索引：`information_schema.STATISTICS`（`INDEX_NAME`、`NON_UNIQUE`、`SEQ_IN_INDEX`、`COLUMN_NAME`），按索引聚合为字段有序数组。
  - 建表语句：`SHOW CREATE TABLE`（视图返回 `CREATE VIEW`）。
  - 库列表：`SHOW DATABASES` 后剔除 `information_schema` / `performance_schema` / `mysql` / `sys`。
- **Rationale**：FR-014 要求字段/索引/DDL 三类且结构对齐 Navicat；全部走元数据视图，不执行任何用户 SQL（FR-016 只读）。
- **Alternatives considered**：只给 DDL 不给结构化字段——拒绝：前端要按列渲染表格，DDL 需解析；用 `DESCRIBE`——拒绝：缺注释与索引聚合信息。

### D9 标识符安全：表名只来自元数据白名单 + 反引号转义

- **Decision**：`SHOW CREATE TABLE` 的表名取自本次 `information_schema.TABLES` 查询结果（而非直接信任路径参数），并对标识符做 `` ` `` → ` `` `` 转义；路径参数中的表名先用于在白名单里定位，定位不到即 404。
- **Rationale**：杜绝通过表名注入 DDL/越权读取；也避免"路径里的表名"与"实际存在的表"不一致时的歧义。
- **Alternatives considered**：参数化绑定标识符——拒绝：MySQL 不支持绑定标识符，只能白名单 + 转义。

### D10 失败分类映射（FR-021）

- **Decision**：按 `mysql.connector` 异常的 `errno` 分类映射到既有领域异常：

| 场景 | errno（示例） | 领域异常 | HTTP |
| :-- | :-- | :-- | :-- |
| 认证失败（用户名/密码错、无库权限） | 1045 / 1044 | `InvalidInputError("数据库认证失败：用户名或密码错误")` | 400 |
| 目标数据库不存在 | 1049 | `InvalidInputError("目标数据库不存在：{db}")` | 400 |
| 地址/端口不可达、连接被拒 | 2003 / 2002 / `InterfaceError` | `UpstreamUnavailableError("数据库", host:port)` | 502 |
| 超时 | 驱动超时 / `wait_for` | `UpstreamTimeoutError("数据库")` | 504 |
| 其它驱动错误 | 其它 | `ServiceUnavailableError("数据库操作失败：{简短原因}")` | 502 |

- **Rationale**：FR-021 要求可区分的中文原因；复用既有异常族，接口层不发明状态码（章程 VI）；前端沿用 `extractErrorMessage` 只读 `message`，无需新解析器（契约单点收口）。
- **Alternatives considered**：在响应体新增 `error_kind` 字段——拒绝：前端无消费方时属"写而不读的死键"（章程 VI）；本次由前端按 message 展示即可。

### D11 前端不改 `http.ts`

- **Decision**：超时由后端保证（10 秒有界 + 504），前端只做 loading/禁用/成功/失败三态；**不**给 `request` 增加 `timeoutMs`。
- **Rationale**：`api/http.ts` 是 11 个领域模块的公共路径，改它会给全部既有接口带来回归面（用户明确要求不破坏其他功能）；后端有界已满足 FR-022。
- **Alternatives considered**：加可选 `timeoutMs`（向后兼容）——拒绝：收益仅是"后端卡死时的前端兜底"，而代价是公共基础设施变更 + 需为所有既有调用回归；留待确有需要时再做。

### D12 前端结构：容器薄、弹窗与纯逻辑下沉

- **Decision**：
  - `api/database-connections.ts`（类型 + 6 个函数；**响应类型不声明 `password`**）
  - `components/Design/DatabaseConfig.tsx`（容器：列表加载、弹窗开关、删除确认）
  - `components/Design/database-config/cards.tsx`（`ConnectionCard` / `NewConnectionCard` / `InfoRow`）
  - `components/Design/database-config/ConnectionFormModal.tsx`（新建/修改共用，打开时回填）
  - `components/Design/database-config/TablesModal.tsx`（左右分栏 + 字段/索引/DDL 三段）
  - `components/Design/database-config/connection-form.ts`（纯函数：字段校验、`canSubmit` 派生、"连接参数是否变更"、失败文案）
  - `components/Design/database-config/table-schema.ts`（纯函数：表名过滤、索引聚合展示模型、字段空值展示）
  - 组件与纯函数各自同名同目录测试；`vitest.config.ts` coverage `include` 登记新增模块。
- **Rationale**：章程 I（≤500 行、单一职责、展示与逻辑分离）+ 既有 `data-engine/`、`mcp-publish/` 的扁平子域约定；纯函数可穷举单测，容器保持薄。
- **Alternatives considered**：单文件实现——拒绝：查看表弹窗 + 表单弹窗 + 卡片必然超 500 行。

### D13 卡片区不用 `ServiceGrid` 分页

- **Decision**：卡片区用 `flex gap-4 flex-wrap`，「新建数据库连接」卡片恒为第一项；不接入 `mcp-publish/ServiceGrid` 的分页。
- **Rationale**：连接数量是"个位数到二十"量级，分页无价值；而分页会把新建入口挤到第二页，违反 FR-002 的"卡片区有新建卡片"直觉。
- **Alternatives considered**：把新建卡片作为哨兵项传入 `ServiceGrid`——拒绝：语义别扭（空态/分页语义都需特判）。

### D14 无障碍落点

- **Decision**：左侧表列表用真实 `<button>` 列表 + `aria-current="true"` 标识选中（不裸用 div）；搜索框、`Select`、`Input` 补 `aria-label`；「确认」禁用用 `okButtonProps.disabled`（可见禁用态）并配一行辅助说明文案；二次确认用 `Modal.confirm`（含连接名）。
- **Rationale**：章程 IV（键盘可达、焦点可见、异步三态、禁用态可见）；`frontend/src/utils/a11y.ts` 的 `clickableProps` 仅用于"必须是 div"的场景，本特性直接用 button 更规范。
- **Alternatives considered**：用 `role="listbox"`/`option`——拒绝：列表内含搜索框与表数量，不是标准 listbox 结构，用 button 列表语义更诚实。

### D15 性能口径

- **Decision**：清单端点（读本地 JSON）按章程 V 的 P95 < 200ms 口径登记并实测；含 MySQL 的端点属"外部长耗时集成"，按章程 V 要求显式声明超时（10s）与降级（错误分类），不套 200ms 口径。表清单一次查询、单表 schema 在同一连接内执行 3 条语句（无 N+1）。
- **Rationale**：章程 V 明确"不含 LLM 调用与外部长耗时集成；此类 MUST 异步化或显式声明超时与降级策略"。
- **Alternatives considered**：把表结构缓存到本地文件——拒绝：spec 明确"不缓存表结构，每次实时读取"，且缓存会与真实库漂移。

### D16 后端覆盖率门禁：缺口与处理

- **Decision**：后端沿用 `unittest`（不引入 pytest 作为 runner），**新增开发期依赖 `coverage`**（写入新建的 `core-backend/requirements-dev.txt`）并配 `.coveragerc`（`include` 仅本特性新增模块、`fail_under = 80`），门禁命令 `python -m coverage run -m unittest tests.test_database_connections && python -m coverage report --fail-under=80`。
- **Rationale**：章程 III 要求核心单元覆盖率 ≥80% 且"覆盖率门禁 MUST 有配置文件与阈值"；宿主机实测未安装 coverage/pytest，现状无任何后端覆盖率门禁。`coverage` 是唯一能对 stdlib unittest 产出分支/行覆盖率的最小工具。
- **Alternatives considered**：① `pytest-cov`——拒绝：需同时引入 pytest 作为 runner，与现状 21 个 unittest 文件冲突；② 不测覆盖率、只写用例——拒绝：违反章程 III；若维护者不接受新增开发期依赖，则按章程 III 允许的"计划中记录豁免理由与补测期限"在 tasks.md 显式登记（见 plan 的 Complexity Tracking）。

## 遗留澄清

无。Technical Context 中的全部未知项（驱动可用性、超时策略、落盘结构、并发策略、失败分类、表结构口径、前端结构与门禁）均已在上文定稿。
