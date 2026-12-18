"""数据库接口（`.data/business_interfaces/interfaces.yaml`）的契约测试（service 层）。

覆盖：文件缺失/空/损坏、结构非法、原子写、**读取不产生写入**（人工编辑保留）、列类型映射、
四类操作的 schema 生成、冲突/覆盖、级联（改名/删除）、重新生成、自定义 SQL 的参数与输出列、
汇总计数。

不触碰真实 ``.data/business_interfaces`` 与真实 MySQL：清单路径重定向到临时目录，
``database_connections`` 的取数入口与 ``mcp_lifecycle`` 的重启全部打桩（章程 III）。
单条命令复现：
    cd core-backend && python -m unittest tests.test_database_interfaces -v
"""

import asyncio
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from errors import (  # noqa: E402
    InternalError,
    InvalidInputError,
    NotFoundError,
    ResourceConflictError,
)
from schemas.database import DatabaseConnection  # noqa: E402
from services import database_connections, database_interfaces as service, mcp_lifecycle  # noqa: E402
from services.interface_schema import json_schema_of_column  # noqa: E402

RESTART_OK = {"service": "business", "running": True, "message": "business-mcp 已重启并就绪"}


def column(data_type: str, column_type: str = "", comment: str = "", *, name: str = "col",
           nullable: bool = True, column_default=None, column_key: str = "",
           auto_increment: bool = False) -> dict:
    """构造 ``mysql_client.table_schema`` 的列字典（只取生成用得到的字段）。"""
    return {
        "name": name,
        "data_type": data_type,
        "column_type": column_type or data_type,
        "nullable": nullable,
        "column_default": column_default,
        "column_key": column_key,
        "auto_increment": auto_increment,
        "comment": comment,
        "position": 1,
    }


def schema_of(*columns: dict, table: str = "purchase_record", kind: str = "BASE TABLE") -> dict:
    return {"database": "d", "table": table, "type": kind, "comment": "", "columns": list(columns),
            "indexes": [], "ddl": ""}


ORDER_COLUMNS = (
    column("varchar", "varchar(32)", "采购单号", name="purchaseOrderId", nullable=False, column_key="PRI"),
    column("varchar", "varchar(64)", "原材料名称", name="rawMaterialName", nullable=False, column_default=""),
    column("int", "int(11)", "数量", name="arrivalQuantity"),
    column("datetime", "datetime", "创建时间", name="createdAt", column_default="CURRENT_TIMESTAMP"),
    column("bigint", "bigint(20)", "", name="id", nullable=False, column_key="PRI", auto_increment=True),
)


def make_conn(**over) -> DatabaseConnection:
    data = {
        "name": "onto_material", "host": "h", "port": 3306, "username": "u", "password": "p",
        "database": "onto_material", "allow_custom_sql": True,
        "created_at": "2026-12-06T00:00:00+00:00", "updated_at": "2026-12-06T00:00:00+00:00",
    }
    data.update(over)
    return DatabaseConnection(**data)


class StorageCase(unittest.TestCase):
    """公共夹具：清单文件重定向到临时目录。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self._origin = service.INTERFACES_FILE
        service.INTERFACES_FILE = Path(self._tmp.name) / "business_interfaces" / "interfaces.yaml"
        self.addCleanup(lambda: setattr(service, "INTERFACES_FILE", self._origin))

    def _write_raw(self, content: str) -> Path:
        path = Path(service.INTERFACES_FILE)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return path


class ReadCase(StorageCase):
    def test_missing_file_returns_empty(self):
        self.assertEqual(service.read_all(), [])

    def test_empty_file_returns_empty(self):
        self._write_raw("")
        self.assertEqual(service.read_all(), [])

    def test_missing_tools_key_returns_empty(self):
        self._write_raw("other: 1\n")
        self.assertEqual(service.read_all(), [])

    def test_empty_tools_returns_empty(self):
        self._write_raw("tools: []\n")
        self.assertEqual(service.read_all(), [])

    def test_corrupted_yaml_raises_internal_error(self):
        self._write_raw("tools: [{name: x\n")
        with self.assertRaises(InternalError) as ctx:
            service.read_all()
        self.assertEqual(ctx.exception.status_code, 500)
        self.assertIn("无法解析", str(ctx.exception.detail))

    def test_tools_not_array_raises(self):
        self._write_raw("tools: {name: x}\n")
        with self.assertRaises(InternalError):
            service.read_all()

    def test_top_level_not_object_raises(self):
        self._write_raw("- name: x\n")
        with self.assertRaises(InternalError):
            service.read_all()

    def test_entry_not_object_raises(self):
        self._write_raw("tools:\n  - name: x\n  - 42\n")
        with self.assertRaises(InternalError) as ctx:
            service.read_all()
        self.assertIn("tools[1]", str(ctx.exception.detail))

    def test_read_does_not_write_file(self):
        """FR-020：读取路径不得写文件，人工编辑与注释必须原样保留。"""
        content = "# 人工编辑：本行注释必须保留\ntools:\n  - name: query_a\n    title: 查询 A\n"
        path = self._write_raw(content)
        before = sorted(p.name for p in path.parent.iterdir())

        tools = service.read_all()

        self.assertEqual(tools, [{"name": "query_a", "title": "查询 A"}])
        self.assertEqual(path.read_text(encoding="utf-8"), content)
        self.assertEqual(sorted(p.name for p in path.parent.iterdir()), before)


class WriteCase(StorageCase):
    def test_write_then_read_roundtrip(self):
        tools = [{"name": "query_a", "title": "查询 A", "sql": {"op": "query"}}]
        service._write_all(tools)
        self.assertEqual(service.read_all(), tools)

    def test_write_is_atomic_without_tmp_leftover(self):
        service._write_all([{"name": "query_a"}])
        service._write_all([{"name": "query_b"}])
        path = Path(service.INTERFACES_FILE)
        self.assertEqual([p.name for p in path.parent.iterdir()], [path.name])
        self.assertEqual(service.read_all(), [{"name": "query_b"}])

    def test_write_empty_list_produces_empty_tools(self):
        service._write_all([])
        self.assertEqual(service.read_all(), [])


class TypeMappingCase(unittest.TestCase):
    def assert_schema(self, col: dict, **expected):
        self.assertEqual(json_schema_of_column(col), expected)

    def test_varchar_with_length(self):
        self.assert_schema(column("varchar", "varchar(64)"), type="string", maxLength=64)

    def test_char_with_length(self):
        self.assert_schema(column("char", "char(4)"), type="string", maxLength=4)

    def test_text_has_no_length(self):
        self.assert_schema(column("text", "text"), type="string")

    def test_tinyint_one_is_boolean(self):
        self.assert_schema(column("tinyint", "tinyint(1)"), type="boolean")

    def test_tinyint_one_unsigned_is_boolean(self):
        self.assert_schema(column("tinyint", "tinyint(1) unsigned"), type="boolean")

    def test_tinyint_is_integer(self):
        self.assert_schema(column("tinyint", "tinyint(4)"), type="integer")

    def test_bigint_carries_int64(self):
        self.assert_schema(column("bigint", "bigint(20)"), type="integer", format="int64")

    def test_decimal_is_string_with_note(self):
        self.assert_schema(column("decimal", "decimal(10,2)"), type="string", description="小数字符串，保精度")

    def test_double_is_number(self):
        self.assert_schema(column("double", "double"), type="number")

    def test_date_carries_format(self):
        self.assert_schema(column("date", "date"), type="string", format="date")

    def test_datetime_carries_format(self):
        self.assert_schema(column("datetime", "datetime"), type="string", format="date-time")

    def test_enum_values_parsed(self):
        self.assert_schema(column("enum", "enum('a','b')"), type="string", enum=["a", "b"])

    def test_enum_with_quotes_and_comma(self):
        self.assert_schema(column("enum", "enum('a''b','c,d')"), type="string", enum=["a'b", "c,d"])

    def test_json_is_object(self):
        self.assert_schema(column("json", "json"), type="object")

    def test_blob_is_string_with_note(self):
        self.assert_schema(
            column("blob", "blob"), type="string", description="二进制或暂不支持的类型，按字符串返回")

    def test_comment_wins_over_note(self):
        self.assert_schema(
            column("varchar", "varchar(32)", "原材料编号"), type="string", maxLength=32,
            description="原材料编号")

    def test_no_comment_adds_no_description(self):
        self.assertNotIn("description", json_schema_of_column(column("int", "int(11)")))


class BuildToolsCase(unittest.TestCase):
    """四类操作的声明生成（data-model §2.1 / §2.2 / §2.3）。"""

    def setUp(self):
        self.schema = schema_of(*ORDER_COLUMNS)
        self.conn = make_conn()

    def build(self, ops):
        return service.build_tools(self.conn.name, self.schema, ops)

    def test_query_defaults_to_all_columns_with_paging(self):
        tools, warnings = self.build([{"op": "query"}])
        tool = tools[0]
        self.assertEqual(tool["name"], "query_purchase_record")
        self.assertEqual(tool["title"], "查询 purchase_record")
        self.assertEqual(tool["sql"]["select"], [c["name"] for c in ORDER_COLUMNS])
        self.assertEqual(tool["sql"]["where"], [])
        props = tool["inputSchema"]["properties"]
        self.assertEqual(props["limit"], {"type": "integer", "minimum": 1, "maximum": 500, "default": 100})
        self.assertEqual(props["offset"], {"type": "integer", "minimum": 0, "default": 0})
        self.assertNotIn("required", tool["inputSchema"])
        self.assertEqual(tool["outputSchema"]["required"], ["result"])
        self.assertEqual(list(tool["outputSchema"]["properties"]["result"]["items"]["properties"]),
                         [c["name"] for c in ORDER_COLUMNS])
        self.assertEqual(warnings, [])

    def test_query_filters_are_optional(self):
        tools, _ = self.build([{"op": "query", "params": ["purchaseOrderId"], "output_fields": ["createdAt"]}])
        tool = tools[0]
        self.assertEqual(tool["sql"]["where"], ["purchaseOrderId"])
        self.assertIn("purchaseOrderId", tool["inputSchema"]["properties"])
        self.assertNotIn("required", tool["inputSchema"])
        self.assertEqual(list(tool["outputSchema"]["properties"]["result"]["items"]["properties"]), ["createdAt"])

    # ─── 入参必填方式（and / or，2026-12-07）──────────────────────────────────

    def test_query_require_all_marks_every_filter_required(self):
        tools, _ = self.build([{"op": "query", "params": ["purchaseOrderId", "rawMaterialName"],
                                "require": {"mode": "all"}}])
        tool = tools[0]
        self.assertEqual(tool["sql"]["require_all"], ["purchaseOrderId", "rawMaterialName"])
        self.assertNotIn("require_any", tool["sql"])
        self.assertEqual(tool["inputSchema"]["required"], ["purchaseOrderId", "rawMaterialName"])
        self.assertNotIn("anyOf", tool["inputSchema"])
        self.assertIn("必传", tool["description"])

    def test_query_require_any_becomes_anyof(self):
        tools, _ = self.build([{"op": "query", "params": ["purchaseOrderId", "rawMaterialName"],
                                "require": {"mode": "any"}}])
        tool = tools[0]
        self.assertEqual(tool["sql"]["require_any"], ["purchaseOrderId", "rawMaterialName"])
        self.assertNotIn("require_all", tool["sql"])
        self.assertEqual(tool["inputSchema"]["anyOf"],
                         [{"required": ["purchaseOrderId"]}, {"required": ["rawMaterialName"]}])
        self.assertNotIn("required", tool["inputSchema"])
        self.assertIn("至少需传一个", tool["description"])

    def test_query_fuzzy_only_marks_string_columns(self):
        tools, warnings = self.build([{
            "op": "query",
            "params": ["purchaseOrderId", "rawMaterialName", "arrivalQuantity", "createdAt"],
            "fuzzy": True,
        }])
        tool = tools[0]
        self.assertTrue(tool["sql"]["fuzzy"])
        self.assertEqual(tool["sql"]["fuzzy_fields"], ["purchaseOrderId", "rawMaterialName"])
        self.assertEqual(warnings, [])
        props = tool["inputSchema"]["properties"]
        self.assertIn("模糊匹配", props["purchaseOrderId"]["description"])
        self.assertNotIn("模糊匹配", props["arrivalQuantity"].get("description", ""))
        self.assertNotIn("模糊匹配", props["createdAt"].get("description", ""))
        self.assertIn("模糊查询已开启", tool["description"])

    def test_query_fuzzy_without_string_columns_warns(self):
        tools, warnings = self.build([{"op": "query", "params": ["arrivalQuantity"], "fuzzy": True}])
        tool = tools[0]
        self.assertTrue(tool["sql"]["fuzzy"])
        self.assertNotIn("fuzzy_fields", tool["sql"])
        self.assertTrue(any("没有字符串类型的列" in item for item in warnings))

    def test_query_fuzzy_rejects_non_query_ops_and_non_boolean(self):
        with self.assertRaises(InvalidInputError) as ctx:
            self.build([{"op": "create", "fuzzy": True}])
        self.assertIn("只有查询接口", str(ctx.exception.detail))
        with self.assertRaises(InvalidInputError) as ctx:
            self.build([{"op": "query", "fuzzy": "yes"}])
        self.assertIn("布尔值", str(ctx.exception.detail))

    def test_query_require_any_single_field_collapses_to_required(self):
        tools, _ = self.build([{"op": "query", "params": ["purchaseOrderId"], "require": {"mode": "any"}}])
        tool = tools[0]
        self.assertEqual(tool["sql"]["require_all"], ["purchaseOrderId"])
        self.assertNotIn("require_any", tool["sql"])
        self.assertNotIn("anyOf", tool["inputSchema"])
        self.assertEqual(tool["inputSchema"]["required"], ["purchaseOrderId"])

    def test_query_require_group_stays_inside_selected_filters(self):
        tools, _ = self.build([{"op": "query", "params": ["purchaseOrderId", "rawMaterialName", "arrivalQuantity"],
                                "require": {"mode": "any", "fields": ["purchaseOrderId", "rawMaterialName"]}}])
        tool = tools[0]
        self.assertEqual(tool["sql"]["require_any"], ["purchaseOrderId", "rawMaterialName"])
        # 组外字段保持可选
        self.assertNotIn("arrivalQuantity", tool["inputSchema"].get("required", []))
        self.assertEqual(len(tool["inputSchema"]["anyOf"]), 2)

    def test_query_require_field_must_be_selected(self):
        with self.assertRaises(InvalidInputError) as ctx:
            self.build([{"op": "query", "params": ["purchaseOrderId"],
                         "require": {"mode": "all", "fields": ["rawMaterialName"]}}])
        self.assertIn("未选中的", str(ctx.exception.detail))

    def test_query_require_without_filters_rejected(self):
        with self.assertRaises(InvalidInputError) as ctx:
            self.build([{"op": "query", "require": {"mode": "any"}}])
        self.assertIn("请先选择过滤字段", str(ctx.exception.detail))

    def test_query_require_mode_invalid(self):
        with self.assertRaises(InvalidInputError) as ctx:
            self.build([{"op": "query", "params": ["purchaseOrderId"], "require": {"mode": "both"}}])
        self.assertIn("必填方式", str(ctx.exception.detail))

    def test_create_requires_not_null_without_default_and_skips_auto_increment(self):
        tools, _ = self.build([{"op": "create", "output_fields": []}])
        tool = tools[0]
        self.assertEqual(tool["sql"]["write"], ["purchaseOrderId", "rawMaterialName", "arrivalQuantity", "createdAt"])
        self.assertEqual(tool["inputSchema"]["required"], ["purchaseOrderId"])
        self.assertEqual(tool["outputSchema"]["properties"]["affected_rows"], {"type": "integer"})
        self.assertIn("破坏性", tool["description"])

    def test_create_reads_back_when_select_given(self):
        tools, _ = self.build([{"op": "create", "params": ["rawMaterialName"], "output_fields": ["id"]}])
        self.assertEqual(tools[0]["outputSchema"]["required"], ["result"])

    def test_update_requires_primary_key(self):
        tools, _ = self.build([{"op": "update", "params": ["arrivalQuantity"]}])
        tool = tools[0]
        self.assertEqual(tool["inputSchema"]["required"], ["purchaseOrderId", "id"])
        self.assertIn("arrivalQuantity", tool["inputSchema"]["properties"])
        self.assertEqual(tool["outputSchema"]["properties"]["affected_rows"], {"type": "integer"})
        self.assertIn("破坏性", tool["description"])

    def test_delete_only_needs_primary_key(self):
        tools, _ = self.build([{"op": "delete"}])
        tool = tools[0]
        self.assertEqual(sorted(tool["inputSchema"]["properties"]), ["id", "purchaseOrderId"])
        self.assertEqual(tool["outputSchema"]["properties"]["affected_rows"], {"type": "integer"})
        self.assertEqual(tool["sql"]["write"], [])

    def test_tool_name_and_title_can_be_overridden(self):
        tools, _ = self.build([{"op": "query", "tool_name": "query_purchase_records", "title": "查询采购记录"}])
        self.assertEqual(tools[0]["name"], "query_purchase_records")
        self.assertEqual(tools[0]["title"], "查询采购记录")

    def test_invalid_tool_name_rejected(self):
        with self.assertRaises(InvalidInputError):
            self.build([{"op": "query", "tool_name": "1bad name"}])

    def test_duplicate_op_rejected(self):
        with self.assertRaises(InvalidInputError) as ctx:
            self.build([{"op": "query"}, {"op": "query"}])
        self.assertIn("重复的操作", str(ctx.exception.detail))

    def test_view_rejects_write_ops(self):
        with self.assertRaises(InvalidInputError) as ctx:
            service.build_tools(self.conn.name, schema_of(*ORDER_COLUMNS, kind="VIEW"), [{"op": "delete"}])
        self.assertIn("视图", str(ctx.exception.detail))

    def test_view_query_warns(self):
        _, warnings = service.build_tools(self.conn.name, schema_of(*ORDER_COLUMNS, kind="VIEW"), [{"op": "query"}])
        self.assertTrue(any("仅支持查询" in item for item in warnings))

    def test_update_without_primary_key_rejected(self):
        no_pk = schema_of(
            column("varchar", "varchar(8)", "", name="code"),
            column("int", "int(11)", "", name="qty"),
        )
        with self.assertRaises(InvalidInputError) as ctx:
            service.build_tools(self.conn.name, no_pk, [{"op": "update"}])
        self.assertIn("无主键", str(ctx.exception.detail))

    def test_missing_column_reported(self):
        with self.assertRaises(InvalidInputError) as ctx:
            self.build([{"op": "query", "params": ["notExists"]}])
        self.assertIn("列不存在", str(ctx.exception.detail))

    def test_create_rejects_auto_increment_write(self):
        with self.assertRaises(InvalidInputError) as ctx:
            self.build([{"op": "create", "params": ["id"]}])
        self.assertIn("自增列", str(ctx.exception.detail))

    def test_empty_table_columns_rejected(self):
        with self.assertRaises(InvalidInputError):
            service.build_tools(self.conn.name, schema_of(), [{"op": "query"}])


class ServiceCase(StorageCase):
    """CRUD / 级联：取数与重启全部打桩。"""

    def setUp(self):
        super().setUp()
        self.conn = make_conn()
        self.schema = schema_of(*ORDER_COLUMNS)
        self._patches = [
            patch.object(database_connections, "find_connection", return_value=self.conn),
            patch.object(database_connections, "get_table_schema",
                         new=AsyncMock(return_value=self.schema)),
            patch.object(mcp_lifecycle, "restart_business", new=AsyncMock(return_value=dict(RESTART_OK))),
        ]
        for item in self._patches:
            item.start()
            self.addCleanup(item.stop)

    def run_async(self, coro):
        return asyncio.run(coro)

    def create(self, ops, **extra):
        return self.run_async(service.create_interfaces("onto_material", {"table": "purchase_record",
                                                                         "ops": ops, **extra}))

    def test_preview_reports_conflicts_without_writing(self):
        service._write_all([{"name": "query_purchase_record", "sql": {"connection": "onto_material"}}])
        before = Path(service.INTERFACES_FILE).read_text(encoding="utf-8")

        result = self.run_async(service.preview_interfaces("onto_material", {
            "table": "purchase_record", "ops": [{"op": "query"}]}))

        self.assertEqual(result["conflicts"], ["query_purchase_record"])
        self.assertEqual(result["tools"][0]["name"], "query_purchase_record")
        self.assertEqual(Path(service.INTERFACES_FILE).read_text(encoding="utf-8"), before)
        mcp_lifecycle.restart_business.assert_not_awaited()

    def test_create_writes_timestamps_and_returns_summary(self):
        result = self.create([{"op": "query"}, {"op": "create"}])
        self.assertEqual(sorted(result["created"]), ["create_purchase_record", "query_purchase_record"])
        self.assertEqual(result["updated"], [])
        self.assertEqual(result["total"], 2)
        self.assertTrue(result["restart"]["running"])
        stored = service.read_all()
        for tool in stored:
            self.assertTrue(tool["created_at"])
            self.assertEqual(tool["created_at"], tool["updated_at"])

    def test_create_conflict_requires_overwrite(self):
        self.create([{"op": "query", "tool_name": "query_a"}])
        with self.assertRaises(ResourceConflictError) as ctx:
            self.create([{"op": "query", "tool_name": "query_a"}])
        self.assertEqual(ctx.exception.status_code, 409)
        self.assertIn("overwrite=true", str(ctx.exception.detail))

    def test_overwrite_keeps_created_at(self):
        first = self.create([{"op": "query", "tool_name": "query_a"}])
        self.assertTrue(first["created"])
        original = service.read_all()[0]["created_at"]
        with patch.object(service, "_now", return_value="2026-12-07T00:00:00+00:00"):
            result = self.create([{"op": "query", "tool_name": "query_a", "params": ["purchaseOrderId"]}],
                                 overwrite=True)
        self.assertEqual(result["updated"], ["query_a"])
        stored = service.read_all()[0]
        self.assertEqual(stored["created_at"], original)
        self.assertEqual(stored["updated_at"], "2026-12-07T00:00:00+00:00")

    def test_list_projection_and_missing_tables(self):
        self.create([{"op": "query"}])
        with patch.object(database_connections, "existing_tables",
                          new=AsyncMock(return_value=set())):
            result = self.run_async(service.list_interfaces("onto_material"))
        item = result["interfaces"][0]
        self.assertEqual(item["name"], "query_purchase_record")
        self.assertEqual(item["op"], "query")
        self.assertEqual(item["tables"], ["purchase_record"])
        self.assertEqual(item["missing_tables"], ["purchase_record"])
        self.assertEqual(item["param_count"], 0)
        self.assertEqual(item["output_count"], len(ORDER_COLUMNS))
        self.assertIn("inputSchema", item)
        # 列表投影带原始 sql 配置，供前端编辑回显
        self.assertEqual(item["sql"]["table"], "purchase_record")
        self.assertEqual(item["sql"]["op"], "query")

    def test_list_omits_missing_tables_when_check_fails(self):
        self.create([{"op": "query"}])
        with patch.object(database_connections, "existing_tables",
                          new=AsyncMock(side_effect=InvalidInputError("连不上"))):
            result = self.run_async(service.list_interfaces("onto_material"))
        self.assertNotIn("missing_tables", result["interfaces"][0])

    def test_summary_groups_by_connection_and_op(self):
        self.create([{"op": "query"}, {"op": "delete"}])
        summary = service.summary_interfaces()
        self.assertEqual(summary, {"connections": [{
            "connection": "onto_material", "total": 2,
            "by_mode": {"table": 2, "custom": 0, "script": 0},
            "by_op": {"query": 1, "create": 0, "update": 0, "delete": 1},
        }]})

    def test_delete_interface_removes_and_restarts(self):
        self.create([{"op": "query"}])
        result = self.run_async(service.delete_interface("onto_material", "query_purchase_record"))
        self.assertEqual(result["removed"], "query_purchase_record")
        self.assertEqual(result["total"], 0)
        self.assertEqual(service.read_all(), [])

    def test_delete_missing_interface_404(self):
        with self.assertRaises(NotFoundError):
            self.run_async(service.delete_interface("onto_material", "nope"))

    def test_regenerate_preserves_name_title_created_at(self):
        self.create([{"op": "update", "tool_name": "update_order", "title": "改订单",
                      "params": ["arrivalQuantity"]}])
        original = service.read_all()[0]
        with patch.object(service, "_now", return_value="2026-12-08T00:00:00+00:00"):
            result = self.run_async(service.regenerate_interface("onto_material", "update_order"))
        stored = service.read_all()[0]
        self.assertEqual(stored["name"], "update_order")
        self.assertEqual(stored["title"], "改订单")
        self.assertEqual(stored["created_at"], original["created_at"])
        self.assertEqual(stored["updated_at"], "2026-12-08T00:00:00+00:00")
        self.assertEqual(result["interface"], {"name": "update_order",
                                               "updated_at": "2026-12-08T00:00:00+00:00"})

    def test_regenerate_keeps_require_groups(self):
        """必填方式必须随重新生成保留，否则配置会被静默抹掉。"""
        self.create([{"op": "query", "params": ["purchaseOrderId", "rawMaterialName"],
                      "require": {"mode": "any"}}])
        self.run_async(service.regenerate_interface("onto_material", "query_purchase_record"))
        stored = service.read_all()[0]
        self.assertEqual(stored["sql"]["require_any"], ["purchaseOrderId", "rawMaterialName"])
        self.assertEqual(len(stored["inputSchema"]["anyOf"]), 2)

    def test_regenerate_keeps_fuzzy(self):
        self.create([{"op": "query", "params": ["rawMaterialName"], "fuzzy": True}])
        self.run_async(service.regenerate_interface("onto_material", "query_purchase_record"))
        stored = service.read_all()[0]
        self.assertTrue(stored["sql"]["fuzzy"])
        self.assertEqual(stored["sql"]["fuzzy_fields"], ["rawMaterialName"])

    def test_regenerate_missing_column_does_not_write(self):
        self.create([{"op": "query", "params": ["purchaseOrderId"]}])
        before = Path(service.INTERFACES_FILE).read_text(encoding="utf-8")
        shrunk = schema_of(
            column("varchar", "varchar(64)", "", name="rawMaterialName"),
        )
        with patch.object(database_connections, "get_table_schema", new=AsyncMock(return_value=shrunk)):
            with self.assertRaises(InvalidInputError) as ctx:
                self.run_async(service.regenerate_interface("onto_material", "query_purchase_record"))
        self.assertIn("列不存在", str(ctx.exception.detail))
        self.assertEqual(Path(service.INTERFACES_FILE).read_text(encoding="utf-8"), before)

    def test_rename_connection_cascades(self):
        self.create([{"op": "query"}])
        changed = service.rename_connection("onto_material", "new_name")
        self.assertEqual(changed, 1)
        self.assertEqual(service.read_all()[0]["sql"]["connection"], "new_name")

    def test_delete_by_connection_removes_all(self):
        self.create([{"op": "query"}, {"op": "create"}])
        self.assertEqual(service.delete_by_connection("onto_material"), 2)
        self.assertEqual(service.read_all(), [])
        self.assertEqual(service.delete_by_connection("onto_material"), 0)


class CustomSqlCase(ServiceCase):
    """自定义 SQL 的保存路径（T051 / T052 / T053）。"""

    def op(self, **over):
        base = {
            "op": "query", "mode": "custom", "tables": ["purchase_record"],
            "statement": "SELECT rawMaterialName, SUM(arrivalQuantity) AS qty FROM purchase_record "
                         "WHERE createdAt >= :startDate GROUP BY rawMaterialName",
            "sql_params": [{"name": "startDate", "type": "string", "required": True}],
            "output_columns": [{"name": "rawMaterialName", "type": "string"},
                               {"name": "qty", "type": "integer"}],
            "tool_name": "query_summary",
        }
        base.update(over)
        return base

    def test_custom_tool_saved_with_manual_columns(self):
        self.create([self.op()])
        stored = service.read_all()[0]
        self.assertEqual(stored["sql"]["mode"], "custom")
        self.assertEqual(stored["sql"]["tables"], ["purchase_record"])
        self.assertEqual(stored["inputSchema"]["required"], ["startDate"])
        self.assertEqual(list(stored["outputSchema"]["properties"]["result"]["items"]["properties"]),
                         ["rawMaterialName", "qty"])

    def test_custom_projection_exposes_parsed_tables(self):
        """回归（2026-12-11）：自定义接口的涉及表此前恒为空——投影只读 ``sql.table``。

        自定义 SQL 落盘的是 ``sql.tables``（多表），投影必须走同一口径，否则列表「表」列全空，
        连"表已删除"的风险标注也永远给不出来。
        """
        self.create([self.op()])
        with patch.object(database_connections, "existing_tables", new=AsyncMock(return_value=set())):
            result = self.run_async(service.list_interfaces("onto_material"))
        item = result["interfaces"][0]
        self.assertEqual(item["tables"], ["purchase_record"])
        self.assertEqual(item["missing_tables"], ["purchase_record"])
        self.assertEqual(item["sql"]["mode"], "custom")
        self.assertEqual(item["sql"]["statement"], self.op()["statement"])
        self.assertEqual(item["sql"]["params"], [{"name": "startDate", "type": "string", "required": True}])
        self.assertEqual(item["sql"]["tables"], ["purchase_record"])

    def test_custom_regenerate_refreshes_tables_and_description(self):
        """「同步表结构」对自定义接口要一并刷新涉及表与描述，不能留下旧表清单。"""
        self.create([self.op()])
        checked = {"tables": ["purchase_record", "inventory"], "params": ["startDate"],
                   "warnings": [], "statement": "SELECT 1"}
        with patch.object(service.sql_guard, "validate", return_value=checked):
            self.run_async(service.regenerate_interface("onto_material", "query_summary"))
        stored = service.read_all()[0]
        self.assertEqual(stored["sql"]["tables"], ["purchase_record", "inventory"])
        self.assertIn("purchase_record、inventory", stored["description"])

    def test_custom_requires_allow_switch(self):
        with patch.object(database_connections, "find_connection",
                          return_value=make_conn(allow_custom_sql=False)):
            with self.assertRaises(InvalidInputError) as ctx:
                self.create([self.op()])
        self.assertIn("允许自定义 SQL", str(ctx.exception.detail))

    def test_param_without_type_rejected(self):
        with self.assertRaises(InvalidInputError) as ctx:
            self.create([self.op(sql_params=[{"name": "startDate"}])])
        self.assertIn("缺少合法类型", str(ctx.exception.detail))

    def test_undeclared_param_rejected(self):
        with self.assertRaises(InvalidInputError) as ctx:
            self.create([self.op(sql_params=[])])
        self.assertIn("参数未声明类型", str(ctx.exception.detail))

    # ─── 自定义 SQL 的「至少传一个」（2026-12-07）────────────────────────────

    def _two_param_op(self, **over):
        return self.op(
            statement="SELECT rawMaterialName FROM purchase_record "
                      "WHERE (:m IS NULL OR rawMaterialName = :m) AND (:s IS NULL OR status = :s)",
            sql_params=[{"name": "m", "type": "string"}, {"name": "s", "type": "string"}],
            **over,
        )

    def test_custom_require_any_written_to_declaration(self):
        self.create([self._two_param_op(require={"mode": "any", "fields": ["m", "s"]})])
        stored = service.read_all()[0]
        self.assertEqual(stored["sql"]["require_any"], ["m", "s"])
        self.assertEqual(stored["inputSchema"]["anyOf"], [{"required": ["m"]}, {"required": ["s"]}])
        self.assertNotIn("required", stored["inputSchema"])
        self.assertIn("至少需传一个", stored["description"])

    def test_custom_require_any_field_must_be_declared(self):
        with self.assertRaises(InvalidInputError) as ctx:
            self.create([self._two_param_op(require={"mode": "any", "fields": ["m", "ghost"]})])
        self.assertIn("已声明参数", str(ctx.exception.detail))

    def test_custom_require_any_single_param_rejected(self):
        with self.assertRaises(InvalidInputError) as ctx:
            self.create([self._two_param_op(require={"mode": "any", "fields": ["m"]})])
        self.assertIn("至少需要两个参数", str(ctx.exception.detail))

    def test_custom_regenerate_keeps_require_any(self):
        self.create([self._two_param_op(require={"mode": "any", "fields": ["m", "s"]})])
        self.run_async(service.regenerate_interface("onto_material", "query_summary"))
        stored = service.read_all()[0]
        self.assertEqual(stored["sql"]["require_any"], ["m", "s"])
        self.assertEqual(len(stored["inputSchema"]["anyOf"]), 2)

    def test_custom_fuzzy_saved_and_annotated(self):
        self.create([self._two_param_op(fuzzy=True)])
        stored = service.read_all()[0]
        self.assertTrue(stored["sql"]["fuzzy"])
        self.assertIn("模糊查询已开启", stored["description"])
        props = stored["inputSchema"]["properties"]
        self.assertIn("模糊匹配", props["m"]["description"])
        self.assertIn("模糊匹配", props["s"]["description"])

    def test_custom_fuzzy_regenerate_keeps_note(self):
        self.create([self._two_param_op(fuzzy=True)])
        self.run_async(service.regenerate_interface("onto_material", "query_summary"))
        stored = service.read_all()[0]
        self.assertTrue(stored["sql"]["fuzzy"])
        self.assertIn("模糊查询已开启", stored["description"])

    def test_custom_fuzzy_rejects_non_boolean(self):
        with self.assertRaises(InvalidInputError) as ctx:
            self.create([self._two_param_op(fuzzy="yes")])
        self.assertIn("布尔值", str(ctx.exception.detail))

    def test_custom_require_all_rejected(self):
        with self.assertRaises(InvalidInputError) as ctx:
            self.create([self._two_param_op(require={"mode": "all", "fields": ["m", "s"]})])
        self.assertIn("只支持「至少传一个」", str(ctx.exception.detail))

    def test_probe_used_when_columns_not_declared(self):
        probed = [{"name": "qty", "type_code": 3}]
        with patch.object(database_connections, "probe_columns", new=AsyncMock(return_value=probed)):
            self.create([self.op(output_columns=[], sample_values={"startDate": "2026-12-01"})])
        stored = service.read_all()[0]
        self.assertEqual(list(stored["outputSchema"]["properties"]["result"]["items"]["properties"]), ["qty"])

    def test_probe_requires_sample_values(self):
        with self.assertRaises(InvalidInputError) as ctx:
            self.create([self.op(output_columns=[])])
        self.assertIn("示例值", str(ctx.exception.detail))

    def test_probe_endpoint_returns_columns(self):
        probed = [{"name": "qty", "type_code": 246}]
        with patch.object(database_connections, "probe_columns", new=AsyncMock(return_value=probed)):
            result = self.run_async(service.probe_sql("onto_material", {
                "tables": ["purchase_record"],
                "statement": "SELECT SUM(arrivalQuantity) AS qty FROM purchase_record WHERE createdAt >= :d",
                "params": [{"name": "d", "type": "string"}],
                "sample_values": {"d": "2026-12-01"},
            }))
        self.assertEqual(result["columns"], [{"name": "qty", "type": "string"}])

    def test_validate_endpoint_passes_through(self):
        result = self.run_async(service.validate_sql("onto_material", {
            "tables": ["purchase_record"],
            "statement": "SELECT * FROM purchase_record LIMIT 10",
        }))
        self.assertTrue(result["ok"])
        self.assertEqual(result["tables"], ["purchase_record"])


class ScriptCase(ServiceCase):
    """事务接口（``mode: script``）的分流、投影与汇总（016 T013~T016）。"""

    def script_op(self, **over):
        base = {
            "op": "query", "mode": "script", "tables": ["purchase_record"],
            "sql_params": [{"name": "orderId", "type": "string", "required": True}],
            "steps": [{
                "op": "update",
                "statement": "UPDATE purchase_record SET arrivalQuantity = 1 "
                             "WHERE purchaseOrderId = :orderId",
                "expect_affected": 1,
            }],
            "tool_name": "tx_confirm_arrival",
        }
        base.update(over)
        return base

    def custom_op(self, **over):
        base = {
            "op": "query", "mode": "custom", "tables": ["purchase_record"],
            "statement": "SELECT purchaseOrderId FROM purchase_record LIMIT 10",
            "output_columns": [{"name": "purchaseOrderId", "type": "string"}],
            "tool_name": "query_summary",
        }
        base.update(over)
        return base

    # ─── 分流（T014）──────────────────────────────────────────────────────

    def test_three_modes_coexist_in_one_batch(self):
        result = self.create([{"op": "query", "tool_name": "query_a"}, self.custom_op(),
                              self.script_op()])
        self.assertEqual(sorted(result["created"]),
                         ["query_a", "query_summary", "tx_confirm_arrival"])

    def test_same_op_different_mode_is_not_duplicate(self):
        """表查询与事务接口的 ``op`` 都是 ``query``，但它们是不同接口，不能互判重复。"""
        self.create([{"op": "query", "tool_name": "query_a"}, self.script_op()])
        self.assertEqual(len(service.read_all()), 2)

    def test_two_script_ops_rejected(self):
        with self.assertRaises(InvalidInputError) as ctx:
            self.create([self.script_op(), self.script_op(tool_name="tx_other")])
        self.assertIn("重复的自定义事务", str(ctx.exception.detail))

    def test_script_does_not_require_table_field(self):
        """纯事务接口不需要 ``table``：表清单在 ``op.tables`` 里。"""
        result = self.run_async(service.create_interfaces("onto_material", {
            "ops": [self.script_op()]}))
        self.assertEqual(result["created"], ["tx_confirm_arrival"])

    def test_script_does_not_read_table_schema(self):
        self.create([self.script_op()])
        database_connections.get_table_schema.assert_not_awaited()

    def test_script_requires_allow_switch(self):
        with patch.object(database_connections, "find_connection",
                          return_value=make_conn(allow_custom_sql=False)):
            with self.assertRaises(InvalidInputError) as ctx:
                self.create([self.script_op()])
        self.assertIn("允许自定义 SQL", str(ctx.exception.detail))

    def test_regenerate_rejected(self):
        self.create([self.script_op()])
        with self.assertRaises(InvalidInputError) as ctx:
            self.run_async(service.regenerate_interface("onto_material", "tx_confirm_arrival"))
        self.assertIn("不支持重新生成", str(ctx.exception.detail))

    # ─── 投影（T015）──────────────────────────────────────────────────────

    def test_projection_exposes_mode_and_steps(self):
        self.create([self.script_op()])
        item = self.run_async(service.list_interfaces("onto_material"))["interfaces"][0]
        self.assertEqual(item["mode"], "script")
        self.assertEqual(item["steps"], [{
            "op": "update",
            "statement": "UPDATE purchase_record SET arrivalQuantity = 1 "
                         "WHERE purchaseOrderId = :orderId",
            "expect_affected": 1,
        }])
        # output_count 只数 result.items.properties，不把 steps 摘要算进输出列
        self.assertEqual(item["output_count"], 1)
        self.assertEqual(item["tables"], ["purchase_record"])
        # 原始 steps/output_step/output_columns 随 sql 返回，编辑弹窗可完整回显
        self.assertEqual(item["sql"]["steps"], item["steps"])
        self.assertEqual(item["sql"]["output_step"], 1)
        self.assertEqual(item["sql"]["output_columns"], [{"name": "affected_rows", "type": "integer"}])

    def test_projection_keeps_steps_out_of_table_and_custom(self):
        self.create([{"op": "query", "tool_name": "query_a"}, self.custom_op()])
        items = {item["name"]: item for item in
                 self.run_async(service.list_interfaces("onto_material"))["interfaces"]}
        self.assertEqual(items["query_a"]["mode"], "table")
        self.assertNotIn("steps", items["query_a"])
        self.assertEqual(items["query_summary"]["mode"], "custom")
        self.assertNotIn("steps", items["query_summary"])

    # ─── 汇总（T016）──────────────────────────────────────────────────────

    def test_legacy_file_without_mode_is_read_without_migration(self):
        """013 时代的清单没有 `mode` 键：读取按 `table` 归类，且**不得**触发任何回写迁移。"""
        self.create([{"op": "query", "tool_name": "query_a"}])
        path = Path(service.INTERFACES_FILE)
        legacy = "\n".join(
            line for line in path.read_text(encoding="utf-8").splitlines() if "mode:" not in line
        )
        path.write_text(legacy, encoding="utf-8")

        with patch.object(service.fs_store, "write_yaml",
                          side_effect=AssertionError("读取不得回写清单")):
            items = self.run_async(service.list_interfaces("onto_material"))["interfaces"]
            summary = service.summary_interfaces()

        self.assertEqual(items[0]["mode"], "table")
        self.assertNotIn("steps", items[0])
        self.assertEqual(summary["connections"][0]["by_mode"],
                         {"table": 1, "custom": 0, "script": 0})

    def test_summary_counts_script_separately_from_by_op(self):
        self.create([{"op": "query", "tool_name": "query_a"}, self.script_op()])
        bucket = service.summary_interfaces()["connections"][0]
        self.assertEqual(bucket["total"], 2)
        self.assertEqual(bucket["by_mode"], {"table": 1, "custom": 0, "script": 1})
        # 事务接口不计入 by_op：否则「查」的计数会把写操作接口算进来
        self.assertEqual(bucket["by_op"], {"query": 1, "create": 0, "update": 0, "delete": 0})


if __name__ == "__main__":
    unittest.main()
