# Quickstart：数据引擎 — 数据库配置（验证指南）

**Feature**: `012-database-config` | **Date**: 2026-12-05

本文是**可运行的验证指南**：前置条件 → 启动 → 场景走查 → 自动化测试 → 回滚。实现细节见 [plan.md](./plan.md)、[data-model.md](./data-model.md)、[contracts/rest-api.md](./contracts/rest-api.md)、[contracts/table-schema.md](./contracts/table-schema.md)。

## 0. 前置条件

| 项 | 要求 |
| :-- | :-- |
| Python | 3.10+（容器 3.12；宿主机实测 3.13），已安装 `core-backend/requirements.txt`（含 `mysql-connector-python==9.2.0`） |
| 前端 | Node 18+，`cd frontend && npm install` |
| 可连的 MySQL | 任一可访问实例即可。仓库自带 `optonto-mysql`（`docker compose up -d optonto-mysql`，宿主端口 **3307**，凭据见 `config/.env` 的 `DB_USERNAME` / `DB_PASSWORD` / `DB_NAME`）。**不要把密码写进代码或文档** |
| 后端启动 | `cd core-backend && python run.py`（监听 8001）；前端 `cd frontend && npm run dev`（端口 81），经 Nginx/Vite 代理访问 `/api` |

> 若宿主机未安装依赖：`pip install -r core-backend/requirements.txt`；后端覆盖率门禁另需 `pip install -r core-backend/requirements-dev.txt`。

## 1. 场景走查（人工，对应 spec 验收）

### 场景 A — 新建连接（US1 / FR-005 ~ FR-012）

1. 进入任一本体设计页 → 左侧「数据引擎」→「数据库配置」。
2. 期望：卡片区只有一张「新建数据库连接」卡片（中央加号）+ 空态引导文案；面包屑显示「数据库配置」（**不是**「接口映射」）。
3. 点击新建卡片 → 弹窗：类型默认 MySQL；「选择数据库」与「确认」均为**可见禁用态**。
4. 填名称/地址/端口/用户名/密码 → 点「测试」：
   - 成功：按钮进入加载态后恢复，下拉被激活并列出业务库（**不含** `information_schema` / `performance_schema` / `mysql` / `sys`）；
   - 失败（故意填错密码）：出现「数据库认证失败」类提示，下拉保持禁用。
5. 未选库时「确认」仍禁用；选定库后「确认」可点 → 点击 → 弹窗关闭，卡片区出现新卡片（名称 / 地址 / 端口 / 数据库 + 修改 / 删除 / 查看表）。
6. 点「取消」重开弹窗填一半内容再取消 → 卡片区与配置无变化。
7. 刷新页面 → 卡片仍在；重启后端 → 卡片仍在（落盘 `.data/database/connections.json`）。

### 场景 B — 查看表结构（US2 / FR-013 ~ FR-016）

1. 卡片点「查看表」→ 弹窗左右分栏：左侧「表（N）」+ 搜索框 + 表名列表；右侧自动展示第一张表。
2. 期望右侧三段：**字段**（序号/字段名/类型含长度/允许空/默认值/键/自增/注释）、**索引**（索引名/唯一/字段）、**建表语句**。
3. 点击另一张表 → 右侧切换、左侧选中态跟随；搜索表名可过滤；表名超长截断且悬停可见全量。
4. 与直连数据库核对：字段数量、主键与自增标识一致（SC-005）。
5. 弹窗内**没有**任何保存/执行/改表入口（FR-016）。
6. 记录耗时：点击到右侧首表渲染完成 ≤ 1.5 秒（表数 ≤ 200，SC-009）。

### 场景 C — 修改连接（US3 / FR-017 ~ FR-018）

1. 卡片点「修改」→ 弹窗回填类型/名称/地址/端口/用户名/已选数据库；**密码为空**并提示「留空表示不修改密码」。
2. 只改名称 → 保存 → 卡片名称更新，无需重新测试；刷新后仍为新值。
3. 改端口 → 「选择数据库」失效；点「测试」会先提示「修改了地址、端口或用户名，请先填写密码再测试」（旧密码配新地址没有意义），填写密码后重测并重选库才能保存。**只换库 / 只改名**时点「测试」则走 `POST /{name}/probe`（用已保存密码，因为回填不返回密码）。
4. 改名为已存在的连接名 → 提示重名，不落盘。

### 场景 D — 删除连接（US4 / FR-019）

1. 卡片点「删除」→ 二次确认，文案含连接名称。
2. 取消 → 卡片与配置不变；确认 → 卡片消失、`connections.json` 中对应条目消失、提示成功。
3. 刷新页面 → 不再出现。

### 场景 E — 失败与超时（US5 / FR-020 ~ FR-022）

1. 错误密码 → 「认证失败」；错误端口 / 不可达地址 → 「不可达」类提示；不存在的库名 → 「目标数据库不存在」。
2. 每次失败都在 **10 秒内**给出结论（SC-002），无无限转圈。
3. 测试进行中再次点击「测试」→ 不产生重复请求（按钮加载态 + 禁用）。

### 场景 F — 零回归（FR-024）

1. 依次打开「接口映射」「MCP发布」「实例集合」→ 行为与展示与改动前一致。
2. 后端 `GET /health`、`/api/common-functions`、`/api/mcp/published` 响应与改动前一致。
3. 前端 `npm run lint` 0 error；全量单测通过。

### 场景 G — 样式与字体一致性（FR-004 / SC-008）

1. 同一浏览器窗口内先打开「接口映射」，再切到「数据库配置」，对比：正文字体族、页标题与副标题字号、表单标签（`text-xs text-text-muted`）、卡片配色（`bg-dark-card` / `border-dark-border`）、间距节奏。
2. 打开新建弹窗与查看表弹窗，对比 Modal 标题/正文/按钮的字号与配色是否与 MCP发布 的新建弹窗一致。
3. 记录逐项偏离，目标：**偏离项 0**；出现偏离即回到对应组件（T015/T016/T024）改用既有 token 类名，**不得在 `globals.css` 新增字体声明**。

## 2. 自动化测试

### 后端（宿主机，单条命令）

```powershell
cd core-backend
python -m unittest tests.test_database_connections -v
```

- MySQL 全部打桩（不出网）；落盘用临时目录重定向，不触碰真实 `.data/database`。
- 覆盖：每个端点的正常 / 异常 / 边界；密码不出现在任何响应体；并发创建同名只成功一次；并发修改同一连接以后写者为准；清单文件缺失/损坏降级为空清单。
- 覆盖率门禁（需开发期依赖，见 plan 的 Complexity Tracking）：

```powershell
python -m coverage run -m unittest tests.test_database_connections
python -m coverage report --fail-under=80
```

### 前端（宿主机，单条命令）

```powershell
cd frontend
npm run lint
npm run test:coverage
```

- 新增模块必须已在 `vitest.config.ts` 的 coverage `include` 中登记，否则 80% 阈值门禁不覆盖它们（章程 III）。
- 断言注意：antd 的 Modal / Select / message 都挂在 `document.body`（用 `document`/`screen` 测试）；按钮名在两字之间会插空格（用 `/保\s*存/` 之类正则）。

## 3. 性能与口径记录（章程 V）

| 指标 | 口径 | 记录位置 |
| :-- | :-- | :-- |
| 清单端点 P95 | 20 次连续 `GET /api/database-connections` 取 P95，应 < 200ms | tasks.md 实测记录 |
| 探测耗时 | 局域网 MySQL，点击「测试」到下拉可用 ≤ 3 秒 | tasks.md 实测记录 |
| 超时上界 | 不可达地址场景，10 秒内必出失败结论（0 次无限等待） | tasks.md 实测记录 |
| 表结构打开 | 表数 ≤ 200 时 ≤ 1.5 秒 | tasks.md 实测记录 |

## 4. 回滚

本特性为纯新增，回滚只需：

1. 删除新增文件：`core-backend/{routers,services,repositories,schemas}/database*`、`core-backend/tests/test_database_connections.py`、`frontend/src/api/database-connections.ts`、`frontend/src/components/Design/DatabaseConfig.tsx`、`frontend/src/components/Design/database-config/`（含测试）。
2. 还原 6 处接入：`core-backend/config.py`、`core-backend/main.py`、`core-backend/routers/__init__.py`、`frontend/src/app/design/[id]/page.tsx`、`frontend/src/components/Design/DesignContent.tsx`、`frontend/vitest.config.ts`。
3. 数据：删除 `.data/database/` 即可（无其它模块引用该目录）。
4. 开发期依赖：删除 `core-backend/requirements-dev.txt` 与 `.coveragerc`（若已引入）。

## 5. 已知限制（写入验收记录）

- 连接清单的并发保护是**进程内锁**，前提为单进程部署；若改为多 worker 需升级为文件锁或迁移到数据库（research D7）。
- 密码以明文随配置落盘（spec Assumptions），对外不回显、不回传；加密存储属后续安全增强。
- 本期不与接口映射 / MCP 发布的执行链路打通（FR-024）。
