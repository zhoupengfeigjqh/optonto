# 统一返回信封扩展到本体行为与目标 MCP 工具（2026-12-04）

> 决策记录。取代 `contracts/ontology-yaml.md` §7（2026-09-30）中"行为与外部 MCP 工具不在信封范围"的排除条款。

## 1. 问题

同一平台上，调用方看到的返回形状取决于走哪条路：

| 实体 | 当前返回 | 配置里的返回结构 |
| :-- | :-- | :-- |
| 本体函数 / 公共函数 | `{success, data, error}` | 已只写 data 内容 |
| 本体行为 | `{status_code, data}`，且 data 内还有一层业务 `data` | `{code, data{...}}`（业务系统响应体形态） |
| 目标 MCP 工具（business-mcp） | 裸业务体（查询 `{result:[...]}`，写操作扁平对象） | `outputSchema` 写线上真实形状 |

由此产生四个缺陷：

1. **`data.data` 双层**：映射把目标 `result` 改名成 `data`，执行器再包一次 `data`；
2. **`status_code` 是 HTTP 时代残留**，与 `success` 语义重叠；
3. **查询类为协议打补丁**：`structuredContent` 必须是对象，故数组被迫包 `{"result": [...]}`；
4. **写操作映射全空**（实测）：映射值写成 `result.purchaseOrderId`，而写工具返回扁平对象，白名单一条不命中 → `{}`。

## 2. 决策

| 编号 | 决策 |
| :-- | :-- |
| D1 | 四类实体（本体函数 / 公共函数 / 本体行为 / 目标 MCP 工具）出口统一 `{success: bool, data: any, error: {code,message}\|null}`；函数侧已实现，不动 |
| D2 | 配置层只描述 `data` 的内容：行为 `response`、工具 `outputSchema`（`tools.yaml`）都不含 `code`/`message`/`data` 包裹；协议层声明由服务端自动包一层 |
| D3 | **`data` 恒为对象**：数组放进业务字段（查询类沿用 `result`）。不引入"根数组"形态，前端拍平、`mapper` 路径模型、参数编译器因此零改动 |
| D4 | 映射键与值都是 **data 内部的相对路径**，不再出现 `data.` / `result.` 壳名；`result` 只作为目标业务字段名存在 |
| D5 | 失败三分：异常/超时/不可达/HTTP≥400 → 抛错（MCP `isError`，可重试）；业务拒绝（REST `code!=0`）→ `success=false` + `error`（不重试）；结果不可用 → `success=true` 由 data 内字段表达 |
| D6 | 目标侧信封识别：`target.envelope: auto \| success_data_error \| none`，默认 `auto`（顶层 `success` 为布尔才认作信封）；第三方 MCP 不受平台约束，可显式覆盖 |

## 3. 边界（本次不做）

- 不改 `params` 结构与 `mcp-shared/tool_contract` 的参数编译；
- 不引入根数组（D3）；
- 不改 `mcp-shared/mapper.py` 的路径算法与白名单语义；
- 不改函数/公共函数的信封；
- 平台元数据查询工具（`listOnto*` 等）不纳入，仍直接返回数组；
- `ontology_versions/v1.0` 历史存档不改写。

## 4. 契约变更点

| 文件 | 变更 |
| :-- | :-- |
| `contracts/ontology-yaml.md` §2 | `target` 增 `envelope`；映射口径改为 data 内相对路径 |
| `contracts/ontology-yaml.md` §7 | 信封范围扩到四类；删除"行为与外部 MCP 不在信封范围" |
| `contracts/mcp-tools.md` §12 | 记录行为工具返回形状变更与发布容器重建要求 |

## 5. 迁移清单

| 对象 | 迁移 |
| :-- | :-- |
| `behaviors[].response`（8 条） | 删 `code`；`data` 内容提到根（查询类 → `result`，写操作 → 扁平字段） |
| `data_engines[].output_mapping`（8 组） | 键去 `data.`/`data[*].` 前缀；值去 `result.` 前缀；删 `code: code` |
| `business-mcp/config/tools.yaml` | 语义改为"只描述 data"；协议声明由 `server.py` 包装 |
| `.data/templates/onto_template.yaml` | 行为 response 去 `code`（写操作扁平、查询 `result`）；补 VALIDATION 函数示例（`pass`/`reason` 在 response 根上） |
| `core-backend/prompts/ontology_generate.py` | 函数/行为 `response` 口径改为只写 data 内容，禁止 `success`/`data`/`error`/`result`/`code` 包装 |
| `core-backend/prompts/analysis.py` | 附录「行为返回」「函数返回」区分运行时信封与配置层 response；规则描述字段路径改为相对 data |
| 前端类型与展示 | `TargetApiConfig` 增 `envelope`；连接测试展示 `{success,data,error}` |
| 运行中的自建发布容器 | 重建（返回形状随镜像/转发契约变化） |

迁移方式：YAML 解析改结构（禁止文本正则），并校验"字段路径集合（去壳前后）相等"。

## 6. 验收

1. 8 个引擎按各自 data 结构造样例 → 走真实 `mapper` → 每个引擎 `data` 非空（当前写操作 3 个为 `{}`）；
2. 查询空数组、`success=false` 透传、`envelope=none` 的第三方、`code!=0` 四个边界；
3. `business-mcp` 声明的 `outputSchema` 与线上 `structuredContent` 同形（信封包装）；
4. 契约测试与 mapper 单测同步通过；
5. 设计面：目标接口设置可看到完整 data 结构，行为返回结构不再出现 `code`/`data`。
