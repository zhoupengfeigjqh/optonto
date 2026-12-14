# 快速验证：数据库接口 · 事务接口

**Feature**: `016-transactional-interface` | **Date**: 2026-12-13

从「建事务接口」到「失败零写入」的最短验证路径。每个场景含操作、预期与排查点。

---

## 0. 前置

```bash
docker compose up -d optonto-mysql optonto-core-backend optonto-business-mcp frontend
curl -s http://localhost:8001/api/database-connections | jq '.[].name'   # 已有 onto_material
curl -s http://localhost:8004/health
```

1. 连接需开启「允许自定义 SQL」（`allow_custom_sql`）——该开关是「允许手写 SQL（查询或写事务）」总闸，
   关闭时两个入口都不渲染；
2. 建议该连接使用具备写权限的账号（写权限由数据库账号决定，平台只做提示）。

取一组真实数据（后续命令用变量代入）：

```bash
docker exec -it optonto-mysql mysql -uroot -p onto_material -e "
  SELECT raw_material_id, available_quantity, consumed_quantity FROM inventory ORDER BY id LIMIT 3;
  SELECT purchase_order_id, status FROM purchase_record ORDER BY id LIMIT 3;"
```

设 `M=<原材料编号>`、`PO=<采购单号>`、`Q=<可用数量减 1 的正整数>`。

---

## 场景 A：创建两步事务接口（扣库存 + 改单据状态）

1. 前端「数据引擎 → 数据库配置」→ 卡片「创建接口」；
2. 勾选「使用自定义事务」（在「使用自定义 SQL 查询」右侧），表字段选择与 SQL 编辑器全部隐藏；
3. 勾选表 `inventory`、`purchase_record`；
4. 参数：`materialId(string,必填)`、`qty(number,必填)`、`orderId(string,必填)`；
5. 步骤 1（修改）：
   `UPDATE inventory SET available_quantity = available_quantity - :qty, consumed_quantity = consumed_quantity + :qty WHERE raw_material_id = :materialId AND available_quantity >= :qty`，期望影响 1；
6. 步骤 2（修改）：
   `UPDATE purchase_record SET status = '已入库' WHERE purchase_order_id = :orderId AND status = '待入库'`，期望影响 1；
7. 输出步骤 = 2，输出列留空（等价 `affected_rows`）；
8. 点「预览」→ 工具名 `tx_xxx`，`outputSchema` 含 `steps` 与 `result`；
9. 确认生成。

等价的 REST 校验：

```bash
curl -s -X POST http://localhost:8001/api/database-connections/onto_material/interfaces/preview \
  -H 'Content-Type: application/json' -d '{
  "ops": [{
    "mode": "script", "op": "query", "tool_name": "tx_stock_in",
    "title": "入库事务",
    "tables": ["inventory", "purchase_record"],
    "sql_params": [
      {"name": "materialId", "type": "string", "required": true},
      {"name": "qty", "type": "number", "required": true},
      {"name": "orderId", "type": "string", "required": true}
    ],
    "steps": [
      {"op": "update", "statement": "UPDATE inventory SET available_quantity = available_quantity - :qty, consumed_quantity = consumed_quantity + :qty WHERE raw_material_id = :materialId AND available_quantity >= :qty", "expect_affected": 1},
      {"op": "update", "statement": "UPDATE purchase_record SET status = '"'"'已入库'"'"' WHERE purchase_order_id = :orderId AND status = '"'"'待入库'"'"'", "expect_affected": 1}
    ],
    "output_step": 2
  }]
}' | jq '.tools[0] | {name, sql, inputSchema, outputSchema}'
```

**预期**：`sql.mode == "script"`、`steps` 长度 2、`outputSchema.required == ["steps"]`、
`sql.output_columns == [{name:"affected_rows", type:"integer"}]`（写步骤缺省已显式落盘）；
预览**不落盘**、容器 `StartedAt` 不变。

**排查**：400 时看 `message` 的「第 N 步」；`请先选择数据表` 说明 `_needs_table_schema` 未排除 script 条目。

---

## 场景 B：调用成功（两步全生效）

保存后：

```bash
curl -s http://localhost:8004/tools | jq '.[] | select(.name=="tx_stock_in") | {name, description}'
```

用 MCP 客户端调用（在 core 容器内，避免额外依赖）：

```bash
docker exec -it optonto-core-backend python - <<'PY'
import asyncio
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

ARGS = {"materialId": "M", "qty": 1, "orderId": "PO"}

async def main():
    async with streamablehttp_client("http://optonto-business-mcp:8004/mcp") as (r, w, _):
        async with ClientSession(r, w) as s:
            await s.initialize()
            res = await s.call_tool("tx_stock_in", ARGS)
            print(res.structuredContent)
asyncio.run(main())
PY
```

**预期**：

```json
{"success": true, "data": {"steps": [{"index":1,"op":"update","affected_rows":1,"elapsed_ms":3},
                                    {"index":2,"op":"update","affected_rows":1,"elapsed_ms":2}],
                          "result": [{"affected_rows": 1}]}, "error": null}
```

核对写入：`available_quantity` 减 1、`consumed_quantity` 加 1、单据 `status` 变「已入库」。

---

## 场景 C：第 3 步失败 → 前两步零残留（SC-001 核心验收）

追加第 3 步（新增）制造唯一键冲突 `uk_purchase_order_id`：

- `INSERT INTO purchase_record (purchase_order_id, raw_material_id, raw_material_name, unit, purchase_time, arrival_time, arrival_quantity, supplier_name) VALUES (:orderId, :materialId, 'x', 'kg', CURDATE(), CURDATE(), 1, 'x')`，期望影响 1。

覆盖保存后，让单据回到「待入库」并记录当前库存，再调用：

```bash
docker exec -it optonto-mysql mysql -uroot -p onto_material -e "
  UPDATE purchase_record SET status='待入库' WHERE purchase_order_id='PO';
  SELECT available_quantity, consumed_quantity FROM inventory WHERE raw_material_id='M';"
# 调用 tx_stock_in（materialId=M, qty=Q, orderId=PO）后
docker exec -it optonto-mysql mysql -uroot -p onto_material -e "
  SELECT available_quantity, consumed_quantity FROM inventory WHERE raw_material_id='M';
  SELECT status FROM purchase_record WHERE purchase_order_id='PO';"
```

**预期**：

```json
{"success": false, "data": null,
 "error": {"code":"409","reason":"conflict","message":"第 3 步 …违反唯一约束…",
           "step":3,"rolled_back":true,"retryable":false}}
```

库存与状态**与调用前完全一致**，结果中不出现中间步骤数据。

---

## 场景 D：守卫不满足 → 不执行写

步骤 1 改为守卫查询（只读、加行锁、**必须声明期望行数**）：

- `SELECT available_quantity FROM inventory WHERE raw_material_id = :materialId AND available_quantity >= :qty FOR UPDATE`
- 期望返回行数 `1`（`0` 表示「必须不存在」）
- 步骤 2 为写操作

把 `:qty` 传成大于库存的值后调用。

**预期**：`{"success":false,"error":{"code":"400","reason":"assert_failed","step":1,"rolled_back":true,...}}`，
库存与单据状态不变，且**步骤 2 未执行**（不产生其 `elapsed_ms`）。

---

## 场景 E：并发争抢（20 并发最多 1 成功）

前置：`available_quantity = Q`，接口只扣 `:qty = Q`（只有一次能成功）。

```bash
seq 1 20 | xargs -P 20 -I{} docker exec optonto-core-backend python - <<'PY' | grep -c '"success": true'
# 调用 tx_stock_in（materialId=M, qty=Q, orderId=PO-{唯一后缀}）并打印 structuredContent
PY
```

**预期**：计数 `1`；其余 19 个为 `assert_failed`（守卫或 CAS 未命中），库存不为负。
若出现 `503 lock_timeout` / `connection_lost` 也属正常（`retryable=true`），但不得出现 2 个以上成功。

---

## 场景 F：创建期拒绝（全部 400，且指出第几步）

| 反例 | 预期 message |
|---|---|
| 连接未开启「允许自定义 SQL」仍调 API | `该连接未开启「允许自定义 SQL」，无法创建事务接口` |
| `steps: []` | `自定义事务至少需要一个步骤` |
| 三个只读查询步骤 | `事务至少需要一个写步骤（insert/update/delete）` |
| 21 个步骤 | `自定义事务最多 20 个步骤` |
| 步骤语句 `DROP TABLE inventory` | `第 N 步：禁止 DDL 与 REPLACE（只允许 INSERT/UPDATE/DELETE/SELECT）` |
| 步骤语句 `REPLACE INTO inventory …` | 同上 |
| 两条语句（`UPDATE …; DELETE …`） | `第 N 步：只允许单条 SQL` |
| 声明 `insert` 但语句是 `UPDATE` | `第 N 步：语句是 UPDATE，与声明的 insert 不一致` |
| 引用未勾选的 `customer_order` | `第 N 步：表 customer_order 不在本次勾选的表内` |
| 用 `:foo` 但未声明 | `第 N 步：参数 foo 未在接口参数中声明` |
| 写步骤省略 `expect_affected` | `第 N 步：写步骤必须声明期望影响行数` |
| 守卫步骤省略 `expect_rows` | `第 N 步：守卫查询必须声明期望返回行数（0 表示必须不存在）` |
| `output_step: 9` | `输出步骤超出范围：9（共 2 步）` |
| `output_step` 指向查询步且无 `output_columns` | `输出步骤是查询步骤，请声明输出列` |
| 事务接口点「重新生成」 | `事务接口不支持重新生成：请编辑步骤后覆盖保存` |

---

## 场景 G：入口互斥、开关受控与三模式共存

1. 连接**关闭**「允许自定义 SQL」→ 打开「新建接口」：**两个入口都不出现**；
2. 开启后：勾选「使用自定义 SQL 查询」→ 再勾选「使用自定义事务」→ 前者自动取消，SQL 草稿不残留；
3. 反序操作同样成立；两者都不勾选 → 仍走原有表操作流程；
4. 同连接创建三类接口后：

```bash
curl -s http://localhost:8001/api/database-interfaces/summary \
  | jq '.connections[] | select(.connection=="onto_material")'
curl -s http://localhost:8001/api/database-connections/onto_material/interfaces \
  | jq '.interfaces[] | select(.mode=="script") | {name, mode, steps}'
```

**预期**：`by_mode = {table:1, custom:1, script:1}`，`by_op` **不含**事务接口；
列表里事务条目 `mode="script"` 且带 `steps`（表/自定义条目无 `steps`，`mode` 分别为 table/custom）；
表操作与自定义查询的工具 schema 与改造前逐字一致（SC-004）。

---

## 场景 H：删除事务接口不影响其他接口

```bash
curl -s -X DELETE http://localhost:8001/api/database-connections/onto_material/interfaces/tx_stock_in | jq
curl -s http://localhost:8004/tools | jq '[.[].name]'
```

**预期**：`removed=tx_stock_in`，事务工具消失；表操作与自定义查询工具仍可正常调用。
文件被手工改坏（如 `steps` 少写 `statement`）后重启 → 启动失败，日志指出条目名与第几步。

---

## 失败场景矩阵（SC-001 的 20 组，逐条核对「零部分写入」）

| # | 场景 | 构造方式 | 期望 `reason` / `code` | 数据核对 |
|---|---|---|---|---|
| 1 | 第 2 步断言失败 | `expect_affected: 1` 但条件不命中 | `assert_failed` / 400 | 第 1 步写入不可见 |
| 2 | 第 3 步断言失败 | 同上 | `assert_failed` / 400 | 前两步不可见 |
| 3 | 第 5 步断言失败 | 同上 | `assert_failed` / 400 | 前四步不可见 |
| 4 | 唯一键冲突 | 重复 `purchase_order_id` 插入 | `conflict` / 409 | 全部回滚 |
| 5 | 外键冲突 | 插入不存在的 `raw_material_id` 引用 | `conflict` / 409 | 全部回滚 |
| 6 | NOT NULL 违反 | 插入缺少必填列 | `conflict` / 409 | 全部回滚 |
| 7 | 死锁（1213） | 两会话交叉更新同两行 | `lock_timeout` / 503 | 双方均回滚 |
| 8 | 锁等待超时（1205） | 长事务持锁 > 5s | `lock_timeout` / 503 | 回滚 |
| 9 | 事务中途断连 | 调用中 `docker restart optonto-mysql` | `connection_lost` / 503 | 数据库隐式回滚 |
| 10 | 提交阶段断连 | 提交瞬间断网/杀库 | `upstream_error` / 500，`rolled_back` 省略 | **结果不确定**，核对后人工处理 |
| 11 | 只读语句超时 | 守卫含长查询（`SLEEP` 被禁，用大表笛卡尔） | `upstream_error` / 500 | 回滚 |
| 12 | 参数缺失 | 不传 `qty` | `param_invalid` / 400（`rolled_back:false`） | 零语句执行 |
| 13 | 参数类型不符 | `qty: "abc"` | `param_invalid` / 400 | 零语句执行 |
| 14 | 引用未声明参数 | 语句用 `:foo` | 创建期 400 | 未创建 |
| 15 | 守卫期望 0 但存在 | `expect_rows: 0`，实际 1 行 | `assert_failed` / 400 | 零写入 |
| 16 | 守卫期望 1 但不存在 | `expect_rows: 1`，实际 0 行 | `assert_failed` / 400 | 零写入 |
| 17 | 影响行数 0 vs 期望 1 | 条件不满足的 UPDATE | `assert_failed` / 400 | 零写入 |
| 18 | 影响行数 2 vs 期望 1 | 条件命中两行 | `assert_failed` / 400 | 零写入 |
| 19 | 引用白名单外表 | 语句写 `customer_order` | 创建期 400 | 未创建 |
| 20 | 多语句 / DDL | `UPDATE …; DROP …` | 创建期 400 | 未创建 |

**注意**：#9 与 #10 语义不同——#9 可重试且已回滚；#10 结果不确定，**不得**标记为成功或已回滚。

---

## 故障演练

| 场景 | 操作 | 预期 |
|---|---|---|
| 第 1 步即失败 | 守卫 `expect_rows: 1` 但实际 0 行 | `assert_failed` / `step:1` / `rolled_back:true` |
| 总超时 | 步骤里放大结果集或长事务 | 60s 被 `asyncio.wait_for` 取消，连接已 `rollback` + `close` |
| 步数上限 | 手工在 YAML 写 30 步 | business-mcp 启动失败，日志指出条目名 |
| 混入表模式键 | script 条目里加 `table: t` | business-mcp 启动失败（脚本声明不得含 table/select/…） |
| 旧文件兼容 | 用 013 时代的 `interfaces.yaml` 重启 | 正常启动，无迁移写入 |
| 非事务接口回归 | 调用既有 query/create/update/delete 与 custom 工具 | 信封与字段与改造前逐字一致 |
