# 数据模型：数据引擎 — 数据库配置

**Feature**: `012-database-config` | **Date**: 2026-12-05

本文定义**平台侧持久化**的实体与**只读投影**的外部实体。外部实体（表 / 字段 / 索引 / DDL）不落盘、不缓存，每次实时读取目标库元数据（spec Assumptions）。

## 1. 持久化实体：数据库连接（DatabaseConnection）

平台级共享，无 `ontology_id` / `scenario_id` 归属（spec Assumptions）。落盘位置 `.data/database/connections.json`（JSON 数组，UTF-8，`ensure_ascii=False`，缩进 2）。

| 字段 | 类型 | 必填 | 约束 / 说明 |
| :-- | :-- | :-- | :-- |
| `name` | str | 是 | 资源标识与唯一键；保存前 `strip()`；**区分大小写**去重；长度 1–64；不允许 `/` `\` 与控制字符（会进入 URL 路径） |
| `db_type` | str | 是 | 枚举，当前仅 `"mysql"`；未知类型 → 400（为后续扩展预留，不影响既有记录） |
| `host` | str | 是 | 主机地址或域名；`strip()`；长度 1–255 |
| `port` | int | 是 | 1–65535 的整数；前端默认 3306 |
| `username` | str | 是 | `strip()`；长度 1–64 |
| `password` | str | 是 | **仅落盘与建连使用**；对外一律经 `public_view()` 剥离；修改时请求体可为空串表示"保留原值" |
| `database` | str | 是 | 已选定的数据库名；创建/更新时服务端会真实连接并确认其存在 |
| `created_at` | str | 是 | `datetime.now(timezone.utc).isoformat()`，创建时写入 |
| `updated_at` | str | 是 | 每次更新覆盖 |

**对外投影（`public_view`）**：`name` / `db_type` / `host` / `port` / `username` / `database` / `created_at` / `updated_at` —— **不含 `password`**（FR-023、SC-007；前端类型亦不声明该字段，避免死键）。

**排序**：列表按 `created_at` 升序返回（稳定顺序，避免卡片区在刷新后跳动）；前端不自行重排。

### 校验规则（业务层，失败抛 `errors.*`）

| 规则 | 失败 |
| :-- | :-- |
| 必填项缺失（`db_type` / `name` / `host` / `port` / `username` / `database`；创建时 `password` 亦必填） | `InvalidInputError`（400） |
| `db_type` 不在支持列表 | `InvalidInputError("暂不支持的数据库类型：{x}")` |
| `port` 非整数或越界 | `InvalidInputError("端口必须是 1–65535 的整数")` |
| `name` 非法（空、超长、含 `/` `\` 或控制字符） | `InvalidInputError("连接名称只能包含…")` |
| 名称重复（创建 / 改名） | `ConflictError`（400，复用 `entity_crud.ensure_unique`，`exclude_name` 为原名） |
| 目标不存在（更新 / 删除 / 探测已保存连接 / 查表） | `NotFoundError`（404，复用 `entity_crud.find_index`） |
| 连接参数无法连通 / 认证失败 / 库不存在 | 见 [contracts/rest-api.md](./rest-api.md) 错误分类表 |

### 状态流转

```text
            POST（服务端验证连通 + 库存在 → 落盘）
  不存在 ─────────────────────────────────────────▶ 已保存
     ▲                                                │
     │  DELETE（200，移除清单条目）                     │  PUT（可改名；改连接参数必须重新验证）
     └────────────────────────────────────────────────┘
```

- **创建**：先验证（MySQL 连通 + 库存在）→ 后落盘；验证失败**不写任何记录**（同 `mcp_publish` 的"先起容器、后落注册表"顺序）。
- **更新**：密码为空串 → 沿用已保存密码；其余字段全量替换；`created_at` 保持不变。
- **删除**：按 `name` 定位；不存在 → 404（不做幂等成功，遵循既有 `mcp_publish` 口径）。

### 并发与一致性

- 读改写整段在业务层模块级 `threading.Lock` 临界区内完成；落盘用 `fs_store.write_json`（临时文件 + `os.replace` 原子替换），读方不会看到半成品。
- **前提**：当前部署为单进程（`core-backend/run.py` 单 uvicorn、`Dockerfile` CMD 单进程、无 workers）。若将来改为多 worker，需升级为文件锁或迁移到数据库（见 research D7）。
- **降级**：清单文件缺失 / 内容损坏 / 非数组 → `fs_store.read_json(default=[])` 返回空清单（与 `function_catalog` 口径一致），并记 warning 日志；不抛 500。

## 2. 只读外部实体（不落盘）

### 表（Table）

来源：`information_schema.TABLES`（`TABLE_SCHEMA` = 已保存的 `database`）。

| 字段 | 类型 | 说明 |
| :-- | :-- | :-- |
| `name` | str | 表名（`TABLE_NAME`） |
| `type` | str | `BASE TABLE` 或 `VIEW`（`TABLE_TYPE`），前端据此打标签 |
| `comment` | str | 表注释（`TABLE_COMMENT`，可能为空串） |

排序：按 `name` 升序（`ORDER BY TABLE_NAME`），保证左侧列表稳定。

### 字段（Column）

来源：`information_schema.COLUMNS`，`ORDER BY ORDINAL_POSITION`。

| 字段 | 类型 | 来源列 | 说明 |
| :-- | :-- | :-- | :-- |
| `name` | str | `COLUMN_NAME` | 字段名 |
| `data_type` | str | `DATA_TYPE` | 基础类型（如 `varchar` / `int` / `decimal`） |
| `column_type` | str | `COLUMN_TYPE` | 含长度/精度与枚举值（如 `varchar(64)` / `decimal(10,2)`），前端"类型"列展示此项 |
| `nullable` | bool | `IS_NULLABLE` | `YES` → true |
| `column_default` | str \| null | `COLUMN_DEFAULT` | 无默认值 → null；`CURRENT_TIMESTAMP` 等按库返回原样 |
| `column_key` | str | `COLUMN_KEY` | `PRI` / `UNI` / `MUL` / `""`，前端据此渲染主键/唯一标识 |
| `auto_increment` | bool | `EXTRA` | 含 `auto_increment` → true |
| `comment` | str | `COLUMN_COMMENT` | 字段注释 |
| `position` | int | `ORDINAL_POSITION` | 字段序号（展示顺序的唯一依据） |

### 索引（Index）

来源：`information_schema.STATISTICS`（`ORDER BY INDEX_NAME, SEQ_IN_INDEX`），在业务层按 `INDEX_NAME` 聚合。

| 字段 | 类型 | 说明 |
| :-- | :-- | :-- |
| `name` | str | 索引名（`INDEX_NAME`；`PRIMARY` 即主键索引） |
| `unique` | bool | `NON_UNIQUE == 0` |
| `columns` | list[str] | 按 `SEQ_IN_INDEX` 顺序排列的字段名数组 |

### 建表语句（DDL）

来源：`SHOW CREATE TABLE`（视图返回 `CREATE VIEW`）。表名取自本次表清单白名单并做反引号转义（research D9），输出为单个字符串 `ddl`。

### 表结构响应体（聚合视图）

```json
{
  "database": "onto_material",
  "table": "purchase_order",
  "type": "BASE TABLE",
  "comment": "采购订单",
  "columns": [ /* Column[] */ ],
  "indexes": [ /* Index[] */ ],
  "ddl": "CREATE TABLE `purchase_order` ( ... )"
}
```

## 3. 请求体模型（不入库，仅接口层）

| 模型 | 用途 | 字段 |
| :-- | :-- | :-- |
| `ConnectionPayload` | 创建 / 更新 | `db_type`, `name`, `host`, `port`, `username`, `password`（更新可为空串）, `database` |
| `ProbePayload` | 未保存参数探测 | `db_type`, `host`, `port`, `username`, `password` |

字段约束与校验同 §1；模型定义在 `core-backend/schemas/database.py`（独立模块，避免继续膨胀既有 33KB 的 `schemas/__init__.py`）。

## 4. 关系与边界

- 连接 : 表 = 1 : N（一个连接指向一个已选定数据库，库内所有表/视图）。
- 连接与本体 / 场景 / 接口映射 / MCP 发布**无任何引用关系**（FR-024：本期不打通执行链路），因此删除连接不影响任何既有功能。
- 系统库 `information_schema` / `performance_schema` / `mysql` / `sys` 不进入可选数据库列表（spec Assumptions）。
