# 快速验证：数据库接口（按表生成 MCP 工具）

**Feature**: `013-database-interfaces` | **Date**: 2026-12-06

本文给出从“建连接”到“行为执行”的最短验证路径，每个场景含操作、预期与排查点。

---

## 0. 前置

```bash
# 1) 构建并启动（business-mcp 已挂载 .data，Java 已下线）
docker compose build optonto-business-mcp
docker compose up -d optonto-mysql optonto-business-mcp optonto-core-backend frontend

# 2) 确认数据库有表与数据
docker exec -it optonto-mysql mysql -uroot -p onto_material -e "SHOW TABLES; SELECT COUNT(*) FROM purchase_record;"

# 3) 确认 business-mcp 空清单可启动（首次部署时 interfaces.yaml 不存在）
curl -s http://localhost:8004/health
curl -s http://localhost:8004/tools     # 预期 []
```

**排查**：`/health` 不通先看 `docker logs optonto-business-mcp`；启动失败会打印具体条目。

---

## 场景 A：新建数据库连接（既有能力，前置）

1. 前端 →「数据引擎 → 数据库配置」→「新建数据库连接」；
2. 填 `optonto-mysql / 3306 / root / *** / onto_material` →「测试」→ 选库 → 确认。

**预期**：卡片出现，显示主机/端口/库名；`.data/database/connections.json` 多一条记录。
**排查**：测试失败按提示区分认证/库不存在/不可达/超时。

---

## 场景 B：创建查询接口

1. 卡片点「创建接口」；
2. 选表 `purchase_record` → 勾选「查」；
3. 参数勾选 `purchaseOrderId`、`rawMaterialId`，返回列默认全选；
4. 预览确认：`query_purchase_record`，inputSchema 含两列 + `limit`/`offset`，outputSchema 为 `result` 数组；
5. 确认生成。

**预期**：

```bash
# 文件出现且结构正确
docker exec optonto-core-backend sed -n '1,40p' /app/.data/business_interfaces/interfaces.yaml

# 工具清单可见
curl -s http://localhost:8004/tools | jq '.[].name'      # 含 query_purchase_record

# 探针（平台视角，schema 已剥信封）
curl -s -X POST http://localhost:8001/api/mcp-probe/tools \
  -H 'Content-Type: application/json' \
  -d '{"url":"http://optonto-business-mcp:8004/mcp"}' | jq '.tools[0].dataSchema'
```

**排查**：重启失败看响应里的日志尾部；工具不出现检查 `name` 是否冲突、文件是否落在挂载目录。

---

## 场景 C：创建增 / 改 / 删接口

1. 同一表再次「创建接口」，勾选「增 / 改 / 删」；
2. 确认三类 inputSchema：
   - `create_purchase_record`：非自增列，非空无默认值必填；
   - `update_purchase_record`：仅主键必填；
   - `delete_purchase_record`：仅主键；
3. 生成后确认工具总数为 4。

**预期**：`/tools` 返回 4 个工具；写工具 description 含“破坏性”。

**排查**：无主键表改/删应被禁用；视图只允许查询。

---

## 场景 D：映射页打通

1. 「API映射」→ 某行为 →「目标接口设置」→ 地址填 `http://optonto-business-mcp:8004/mcp` →「连接测试」；
2. 选 `query_purchase_record` → 保存；
3. 打开「输入映射」：左侧本体参数 → 右侧 `purchaseOrderId` 等；
4. 打开「输出映射」：左侧行为返回字段 → 右侧 `result[*].purchaseOrderId` 等；
5. 「连接测试」弹窗填一个真实单号 → 发送。

**预期**：响应为探针外层 `{success:true,data:{success:true,data:{result:[...]},error:null}}`；映射保存后字段显示正常。

**排查**：目标字段为空 → 检查 `/tools` 的 `outputSchema` 是否存在；路径对不上 → 注意映射值相对 `data`，查询类要带 `result[*].`。

---

## 场景 E：运行期四类调用

用 MCP 客户端或 `curl` 走 Streamable HTTP（也可直接在映射页「连接测试」触发）：

```bash
# 查询
docker exec optonto-core-backend python - <<'PY'
import asyncio
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

async def main():
    async with streamablehttp_client("http://optonto-business-mcp:8004/mcp") as (r, w, _):
        async with ClientSession(r, w) as s:
            await s.initialize()
            for name, args in [
                ("query_purchase_record", {"limit": 2}),
                ("create_purchase_record", {"rawMaterialId":"RM-001","rawMaterialName":"测试","unit":"kg",
                                            "arrivalTime":"2026-12-10","arrivalQuantity":1,"supplierName":"测试供应商"}),
                ("update_purchase_record", {"purchaseOrderId":"PO-XXXX","arrivalQuantity":2}),
                ("delete_purchase_record", {"purchaseOrderId":"PO-XXXX"}),
            ]:
                res = await s.call_tool(name, args)
                print(name, res.structuredContent)
asyncio.run(main())
PY
```

**预期**：

| 操作 | 返回 |
|---|---|
| 查询 | `{success:true, data:{result:[...]}, error:null}` |
| 新增 | `{success:true, data:{result:[{...}]}, error:null}` |
| 修改 | `{success:true, data:{affected_rows:1}, error:null}` |
| 删除 | `{success:true, data:{affected_rows:1}, error:null}` |
| 参数缺失 | `{success:false, data:null, error:{code,message}}` |
| 数据库停机 | MCP `isError`（可重试） |

---

## 场景 F：查看 / 重新生成 / 删除 / 空文件

1. 卡片显示 `接口：4 个（查 1 / 增 1 / 改 1 / 删 1）`；
   直接核对汇总接口（一次请求覆盖全部连接）：
   ```bash
   curl -s http://localhost:8001/api/database-interfaces/summary | jq '.connections[] | {connection,total,by_op}'
   ```
2. 「查看接口」→ 左列表 4 条，右详情 schema 与文件一致；关闭不重启（看容器 `StartedAt` 未变）；
3. 给表加一列后「重新生成」→ 预览出现新列，确认后 schema 更新；
   ```bash
   curl -s -X POST http://localhost:8001/api/database-connections/onto_material/interfaces/query_purchase_record/regenerate \
     | jq '.interface.name, .interface.updated_at, .restart.running'
   ```
4. 删除 `delete_*` → 列表 3 条，重启成功；
5. 手工把文件改成 `tools: []` 并重启 → `/tools` 返回 `[]`，服务正常。

**排查**：重新生成报“列不存在”→ 表结构已变，重新勾选。

---

## 场景 G：下线确认

```bash
docker compose config | grep -c business-backend     # 预期 0
curl -s -o /dev/null -w '%{http_code}\n' http://localhost:8080/api/purchase-records  # 预期连接失败
grep -rn "tools.yaml" business-mcp/                   # 预期无引用
```

**预期**：Java 容器不存在、8080 不可访问、REST 分支与 `tools.yaml` 均已移除。

---

## 场景 H：自定义 SQL 查询

1. 在连接编辑里开启「允许自定义 SQL」（`allow_custom_sql`，默认关闭）；建议该连接使用只读账号；
2. 「创建接口」→ 切到「自定义 SQL」→ 勾选 `purchase_record`、`inventory`；
3. 粘贴：

   ```sql
   SELECT p.raw_material_name, SUM(p.arrival_quantity) AS qty, COUNT(*) AS order_count
   FROM purchase_record p
   JOIN inventory i ON i.raw_material_id = p.raw_material_id
   WHERE p.purchase_time >= :startDate
   GROUP BY p.raw_material_name
   ORDER BY qty DESC
   ```

4. 点「校验」→ 通过；点「解析参数」→ 出现 `startDate`，补类型 `string` / `format: date` / 必填；
5. 点「探测输出」→ 列 `raw_material_name/string`、`qty/integer`、`order_count/integer`；
6. 保存 → 重启 → 调用。

```bash
# 校验
curl -s -X POST http://localhost:8001/api/database-connections/onto_material/sql/validate \
  -H 'Content-Type: application/json' \
  -d '{"tables":["purchase_record","inventory"],"statement":"SELECT 1"}' | jq

# 探测（需示例值）
curl -s -X POST http://localhost:8001/api/database-connections/onto_material/sql/probe \
  -H 'Content-Type: application/json' \
  -d '{"tables":["purchase_record"],"statement":"SELECT raw_material_name, SUM(arrival_quantity) qty FROM purchase_record WHERE purchase_time >= :startDate GROUP BY raw_material_name","params":[{"name":"startDate","type":"string","format":"date"}],"sample_values":{"startDate":"2026-12-01"}}' | jq '.columns'
```

**预期**：工具名默认 `query_<自定义名>`，`/tools` 可见；返回 `{result:[...]}`；映射页可选中并映射 `result[*].qty`。

**反例（必须 400）**：`DELETE FROM ...`、多语句、引用未勾选的表、`':startDate'`（字符串内伪参数）、`SLEEP(10)`。

---

## 场景 I：自然语言生成 SQL

1. 自定义模式下点「AI 生成」；
2. 输入“按原材料汇总本月采购量，按数量倒序”；
3. 生成结果填入编辑器（**不自动保存**）；
4. 点「校验」→ 通过 → 补参数类型 → 探测 → 保存。

**预期**：只使用选中表、参数为 `:name`、单条 SELECT。

**反例**：把生成结果手工改成含 `DROP` → 保存被拒；未配置 `LLM_API_KEY` → 提示“未配置模型”，不返回伪造 SQL；模型超时 → 提示手写，编辑器内容不丢。

---

## 故障演练

| 场景 | 操作 | 预期 |
|---|---|---|
| 数据库停机 | `docker stop optonto-mysql` 后调用查询 | MCP `isError`，报文含不可达原因 |
| 文件写坏 | 手工改成非法 YAML 后重启容器 | 启动失败，日志指出行/条目 |
| 连接被删 | 删除连接后重启 | 对应接口在原 `/tools` 中消失（级联删除） |
| 同名冲突 | 用已存在工具名再生成且不覆盖 | 409，提示 `overwrite=true` |
| 自定义 SQL 越界 | 校验时引用未勾选表 | 400，指出越界表名 |
| 自定义 SQL 伪参数 | 参数写在字符串常量内（`':startDate'`） | 400，提示改用 `:name` |
| 自定义 SQL 危险函数 | SQL 含 `SLEEP(10)` | 400，禁止执行 |
| 重启失败 | `docker pause optonto-business-mcp` 后生成 | 响应 `restart.running=false`，文件已保留 |
