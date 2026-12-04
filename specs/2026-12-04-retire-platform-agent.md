# 决策：下线平台内智能体与 MCP 配置页，平台转为 MCP/技能供给方

- 日期：2026-12-04
- 决策人：用户
- 状态：已落地（阶段一、二）；阶段三（技能对外供给、8004 鉴权）待定

## 一、决策

平台定位由「本体建模 + 平台内 agent 运行」收敛为「**本体建模 + MCP/技能供给**」，外部 agent
（Claude / Cursor / 外部编排器）消费平台发布的 MCP 服务与技能。

1. **智能体应用全部下线**：前端「智能体 → 智能体应用」入口与页面、`agent-backend` 的
   agent 运行时（编排 / SSE / HITL 确认 / 执行日志 / 记忆）。
2. **「数据引擎 → MCP配置」页下线**：平台不再维护「给本平台 Agent 用的 MCP 服务清单」。
3. **MCP 服务发布与技能生成保留**：固定服务（8002 / 8004 / 8007）与自建发布（动态容器 + 令牌）
   继续对外提供工具面；技能生成仍在 core（`/api/ontologies/{id}/skills`，LLM 实现在
   `core-backend/llm_utils.py`），不依赖 agent-backend。

### 迁移：设计期 MCP 探针迁入 core

接口映射「目标接口设置」仍需要两件事——列业务系统 MCP 的工具（含 schema）、无 `outputSchema`
时试调一次反推输出。它们原本由 `agent-backend` 的 `POST /mcp-config/tools|call-tool` 提供，
语义是**设计期只读探询**，与智能体无关，故迁入设计面：

| 迁移前 | 迁移后 |
|---|---|
| `POST /agent-api/mcp-config/tools` | `POST /api/mcp-probe/tools` |
| `POST /agent-api/mcp-config/call-tool` | `POST /api/mcp-probe/call-tool` |

实现：`core-backend/services/mcp_probe.py`（连接 / 整形 / 解析，超时取 `mcp-shared/timeouts.py`
唯一来源）+ `core-backend/routers/mcp_probe.py`（薄壳，缺参 400，远端失败折叠为 `success:false`）。
契约与迁移前逐字一致，前端只换地址（`frontend/src/api/mcp.ts`）。

## 二、删除清单

- 前端：`Design/AgentApp.tsx`、`Design/agent/**`（24 文件）、`Design/MCPConfig.tsx`、
  `Design/mcp-config/**`、`api/agent-client.ts`；菜单与面包屑（`app/design/[id]/page.tsx`）、
  内容分支（`DesignContent.tsx`）。旧链接归位：`tab=mcp-config → api-mapping`、
  `tab=agent-app → skill-management`。
- 后端：整个 `agent-backend/`（含 `routes/threads.ts`、`agent/**`、`mcp-config-store.ts`）、
  `docker-compose.yml` 的服务块与 nginx `depends_on`、`nginx.conf` 的 `/agent-api/` 反代。
- 护栏：`core-backend/tests/test_service_topology_consistency.py` 去掉「读 agent 侧 store 校验
  内置地址常量」用例与两项 `MCP_BUILTIN_*` 环境变量校验（该变量只服务于 agent 侧内置服务）。

## 三、保持不变

- 接口映射的保存与运行期执行：`data-engine-executor` 只读映射快照（server_url + tool_name +
  headers），不读 `mcp-config.json`、不调 agent-backend。
- 技能管理（core）、固定服务启停（core `mcp_ctl`）、自建发布全链路（core `mcp_publish`）。
- 「MCP发布 → 查看配置」片段：只保留**宿主地址**一段（给外部客户端）；容器内地址一段随平台内
  Agent 一并移除。业务系统 8004 无鉴权头，故不再读平台 MCP 配置。

## 四、待定（阶段三）

1. **8004 鉴权**：平台内 Agent 的 `business_data` 目录准入闸随 agent 下线消失，而 8004 无鉴权且
   对外暴露 → 外部客户端可直调业务写接口。需在「加 X-MCP-Token」与「收回内网、只发布映射后的
   行为」之间二选一。
2. **技能对外供给**：目前无导出/打包/清单接口；`ontology-query-mcp` 只发布 8 个查询工具、不含
   skills。建议给 8002 增加 `listOntoSkills / getOntoSkill` 两个工具，让外部 agent 只配一个端点
   即可同时拿到本体语义与技能。
3. `specs/contracts/mcp-tools.md` 中「运行面（agent-backend）消费」「复制第二段粘进 MCP 配置」
   等段落已随本决策失效，待契约修订时统一处理。

## 五、验证

- `core-backend`：`python -m unittest tests.test_mcp_probe`（14 用例）+ 拓扑一致性护栏。
- `frontend`：全量 vitest + `eslint`（0 error）+ `tsc --noEmit`（无新增错误）。
