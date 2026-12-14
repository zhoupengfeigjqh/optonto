"""事务接口声明构建（``services/transaction_script.py``）的契约测试。

覆盖（spec 016 FR-013~FR-019、contracts/rest-api.md §5）：
- 落盘 ``sql`` 节的键名与取值（``mode``/``steps``/``output_step``/``output_columns``）；
- ``outputSchema`` 两种口径：写步骤缺省 ``affected_rows``、查询步骤必须手工声明；
- 工具名与标题缺省；
- 创建期 400 文案逐条命中——步骤类错误必须带「第 N 步」，否则用户定位不到哪一步错了。

纯函数层，不连库、不落盘、不重启（章程 III）。
单条命令复现：
    cd core-backend && python -m unittest tests.test_transaction_script -v
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from errors import InvalidInputError  # noqa: E402
from schemas.database import DatabaseConnection  # noqa: E402
from services import transaction_script  # noqa: E402

TABLES = ["purchase_record"]
UPDATE_STEP = {
    "op": "update",
    "statement": "UPDATE purchase_record SET arrivalQuantity = :qty WHERE purchaseOrderId = :orderId",
    "expect_affected": 1,
}
QUERY_STEP = {
    "op": "query",
    "statement": "SELECT purchaseOrderId FROM purchase_record WHERE purchaseOrderId = :orderId FOR UPDATE",
    "expect_rows": 1,
}
PARAMS = [{"name": "orderId", "type": "string", "required": True},
          {"name": "qty", "type": "integer"}]


def make_conn(**over) -> DatabaseConnection:
    data = {"name": "onto_material", "host": "h", "port": 3306, "username": "u", "password": "p",
            "database": "onto_material", "allow_custom_sql": True,
            "created_at": "2026-12-13T00:00:00+00:00", "updated_at": "2026-12-13T00:00:00+00:00"}
    data.update(over)
    return DatabaseConnection(**data)


def op(**over) -> dict:
    base = {
        "op": "query",
        "mode": "script",
        "tables": list(TABLES),
        "sql_params": [dict(param) for param in PARAMS],
        "steps": [dict(UPDATE_STEP)],
        "tool_name": "tx_confirm_arrival",
        "title": "确认到货",
    }
    base.update(over)
    return base


class BuildToolCase(unittest.TestCase):
    """合法声明 → 工具声明的形状。"""

    def build(self, item=None, conn=None):
        return transaction_script.build_script_tool(conn or make_conn(), item or op())

    def test_sql_section_shape(self):
        tool, _warnings = self.build()
        sql = tool["sql"]
        self.assertEqual(set(sql), {"connection", "op", "mode", "tables", "params",
                                    "steps", "output_step", "output_columns"})
        self.assertEqual(sql["connection"], "onto_material")
        self.assertEqual(sql["op"], "query")
        self.assertEqual(sql["mode"], "script")
        self.assertEqual(sql["tables"], TABLES)
        self.assertEqual(sql["steps"], [{
            "op": "update",
            "statement": UPDATE_STEP["statement"],
            "expect_affected": 1,
        }])
        self.assertEqual(sql["params"], PARAMS)

    def test_write_output_step_defaults_to_affected_rows(self):
        tool, _warnings = self.build()
        self.assertEqual(tool["sql"]["output_step"], 1)
        self.assertEqual(tool["sql"]["output_columns"], [{"name": "affected_rows", "type": "integer"}])

    def test_output_schema_for_write_step(self):
        tool, _warnings = self.build()
        schema = tool["outputSchema"]
        self.assertEqual(schema["required"], ["steps", "result"])
        self.assertEqual(list(schema["properties"]["result"]["items"]["properties"]), ["affected_rows"])
        self.assertIn("steps", schema["properties"])

    def test_query_output_step_requires_declared_columns(self):
        item = op(steps=[dict(UPDATE_STEP), dict(QUERY_STEP)], output_step=2,
                  output_columns=[{"name": "purchaseOrderId", "type": "string"}])
        tool, warnings = self.build(item)
        self.assertEqual(tool["sql"]["output_step"], 2)
        self.assertEqual(list(tool["outputSchema"]["properties"]["result"]["items"]["properties"]),
                         ["purchaseOrderId"])
        self.assertTrue(any("第 2 步守卫查询同时作为结果输出" in item for item in warnings))

    def test_query_step_is_normalized_with_expect_rows(self):
        item = op(steps=[dict(UPDATE_STEP), dict(QUERY_STEP)], output_step=2,
                  output_columns=[{"name": "purchaseOrderId", "type": "string"}])
        tool, _warnings = self.build(item)
        self.assertEqual(tool["sql"]["steps"][1], {
            "op": "query",
            "statement": QUERY_STEP["statement"],
            "expect_rows": 1,
        })

    def test_default_tool_name_and_title(self):
        tool, _warnings = self.build(op(tool_name="", title=""))
        self.assertEqual(tool["name"], "tx_custom")
        self.assertEqual(tool["title"], "自定义事务")

    def test_description_states_destructive_and_rollback(self):
        tool, _warnings = self.build()
        self.assertIn("事务", tool["description"])
        self.assertIn("回滚", tool["description"])
        self.assertIn("purchase_record", tool["description"])

    def test_warning_says_writes_and_account_permission(self):
        _tool, warnings = self.build()
        self.assertIn("写操作", warnings[0])
        self.assertIn("权限", warnings[0])

    def test_input_schema_marks_required_param(self):
        tool, _warnings = self.build()
        self.assertEqual(tool["inputSchema"]["required"], ["orderId"])
        self.assertEqual(tool["inputSchema"]["properties"]["qty"], {"type": "integer"})


class RejectCase(unittest.TestCase):
    """创建期 400：文案必须能定位到具体步骤。"""

    def assert_rejected(self, item: dict, keyword: str, conn=None):
        with self.assertRaises(InvalidInputError) as ctx:
            transaction_script.build_script_tool(conn or make_conn(), item)
        self.assertIn(keyword, str(ctx.exception.detail))
        return str(ctx.exception.detail)

    def test_allow_switch_off(self):
        self.assert_rejected(op(), "允许自定义 SQL", conn=make_conn(allow_custom_sql=False))

    def test_missing_steps(self):
        self.assert_rejected(op(steps=[]), "至少需要一个步骤")
        self.assert_rejected(op(steps=None), "至少需要一个步骤")

    def test_too_many_steps(self):
        steps = [dict(UPDATE_STEP) for _ in range(transaction_script.MAX_STEPS + 1)]
        self.assert_rejected(op(steps=steps), "最多 20 个步骤")

    def test_step_must_be_object(self):
        self.assert_rejected(op(steps=["UPDATE purchase_record SET a = 1"]), "第 1 步：步骤必须是对象")

    def test_unknown_step_op(self):
        self.assert_rejected(op(steps=[{"op": "truncate", "statement": "TRUNCATE purchase_record"}]),
                             "第 1 步：不支持的操作")

    def test_empty_step_statement(self):
        self.assert_rejected(op(steps=[{"op": "update", "statement": "  ", "expect_affected": 1}]),
                             "第 1 步：请填写 SQL 语句")

    def test_missing_expect_affected(self):
        self.assert_rejected(op(steps=[{"op": "update", "statement": UPDATE_STEP["statement"]}]),
                             "第 1 步：写步骤必须声明期望影响行数")

    def test_negative_expect_rejected(self):
        self.assert_rejected(op(steps=[{**UPDATE_STEP, "expect_affected": -1}]),
                             "第 1 步：期望行数必须是非负整数")

    def test_bool_expect_rejected(self):
        self.assert_rejected(op(steps=[{**UPDATE_STEP, "expect_affected": True}]),
                             "第 1 步：期望行数必须是非负整数")

    def test_missing_expect_rows(self):
        steps = [dict(UPDATE_STEP), {"op": "query", "statement": QUERY_STEP["statement"]}]
        self.assert_rejected(op(steps=steps), "第 2 步：守卫查询必须声明期望返回行数")

    def test_step_error_carries_step_index(self):
        """第 2 步语句非法时，文案必须指向第 2 步（而不是笼统的「SQL 解析失败」）。"""
        steps = [dict(UPDATE_STEP), {"op": "update", "statement": "DROP TABLE purchase_record",
                                     "expect_affected": 1}]
        self.assert_rejected(op(steps=steps), "第 2 步：")

    def test_undeclared_param(self):
        self.assert_rejected(op(sql_params=[{"name": "orderId", "type": "string"}]),
                             "参数 qty 未在接口参数中声明")

    def test_no_write_step(self):
        self.assert_rejected(op(steps=[dict(QUERY_STEP)]), "事务至少需要一个写步骤")

    def test_tables_required(self):
        self.assert_rejected(op(tables=[]), "请至少勾选一张表")
        self.assert_rejected(op(tables=None), "请至少勾选一张表")

    def test_tables_must_be_list(self):
        self.assert_rejected(op(tables="purchase_record"), "表清单必须是数组")

    def test_output_step_out_of_range(self):
        self.assert_rejected(op(output_step=2), "输出步骤超出范围")

    def test_output_step_must_be_int(self):
        self.assert_rejected(op(output_step="1"), "输出步骤必须是 1..1 的整数")

    def test_query_output_step_needs_columns(self):
        steps = [dict(UPDATE_STEP), dict(QUERY_STEP)]
        self.assert_rejected(op(steps=steps, output_step=2), "输出步骤是查询步骤，请声明输出列")

    def test_write_output_step_only_affected_rows(self):
        self.assert_rejected(op(output_columns=[{"name": "id", "type": "string"}]),
                             "第 1 步：写步骤只能输出 affected_rows")

    def test_invalid_param_type(self):
        self.assert_rejected(op(sql_params=[{"name": "orderId"}]), "缺少合法类型")

    def test_invalid_tool_name(self):
        self.assert_rejected(op(tool_name="1bad"), "工具名不合法")


class ValidateOpCase(unittest.TestCase):
    """``validate_script_op`` 是纯校验入口：只返回归一结果，不碰连接与开关。"""

    def test_returns_normalized_plan(self):
        plan = transaction_script.validate_script_op(op())
        self.assertEqual(set(plan), {"tables", "params", "steps", "output_step",
                                     "output_columns", "warnings"})
        self.assertEqual(plan["steps"][0]["op"], "update")
        self.assertEqual(plan["output_step"], 1)
        self.assertEqual(plan["warnings"], [])


if __name__ == "__main__":
    unittest.main()
