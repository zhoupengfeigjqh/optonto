"""数据库接口端点集成测试（fastapi.testclient，章程 III 强制端点覆盖）。

覆盖：list / preview / create / delete / regenerate / summary / validate-sql / probe-sql /
generate-sql 与 ``POST /api/mcp/{service}/restart`` 的**正常、异常、边界**（400/404/409/500/503/504）。

MySQL、docker、LLM 全部打桩；接口清单重定向到临时目录，不触碰真实 ``.data``。
单条命令复现：
    cd core-backend && python -m unittest tests.test_database_interfaces_api -v
"""

import asyncio
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient  # noqa: E402

from errors import NotFoundError  # noqa: E402
from main import app  # noqa: E402
from schemas.database import DatabaseConnection  # noqa: E402
from services import database_connections  # noqa: E402
from services import database_interfaces as service  # noqa: E402
from services import mcp_lifecycle, sql_generate  # noqa: E402

RESTART_OK = {"service": "business", "running": True, "message": "business-mcp 已重启并就绪"}

COLUMNS = [
    {"name": "purchaseOrderId", "data_type": "varchar", "column_type": "varchar(32)", "nullable": False,
     "column_default": None, "column_key": "PRI", "auto_increment": False, "comment": "采购单号", "position": 1},
    {"name": "rawMaterialName", "data_type": "varchar", "column_type": "varchar(64)", "nullable": False,
     "column_default": "", "column_key": "", "auto_increment": False, "comment": "原材料名称", "position": 2},
    {"name": "arrivalQuantity", "data_type": "int", "column_type": "int(11)", "nullable": True,
     "column_default": None, "column_key": "", "auto_increment": False, "comment": "数量", "position": 3},
]
SCHEMA = {"database": "onto_material", "table": "purchase_record", "type": "BASE TABLE",
          "comment": "", "columns": COLUMNS, "indexes": [], "ddl": ""}


def make_conn(**over) -> DatabaseConnection:
    data = {"name": "onto_material", "host": "h", "port": 3306, "username": "u", "password": "p",
            "database": "onto_material", "allow_custom_sql": True,
            "created_at": "2026-12-06T00:00:00+00:00", "updated_at": "2026-12-06T00:00:00+00:00"}
    data.update(over)
    return DatabaseConnection(**data)


class ApiCase(unittest.TestCase):
    """公共夹具：临时接口清单 + 已保存连接 + 打桩的重启。"""

    conn = None

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self._origin = service.INTERFACES_FILE
        service.INTERFACES_FILE = Path(self._tmp.name) / "business_interfaces" / "interfaces.yaml"
        self.addCleanup(lambda: setattr(service, "INTERFACES_FILE", self._origin))

        conn = self.conn or make_conn()
        patches = [
            patch.object(database_connections, "find_connection", return_value=conn),
            patch.object(database_connections, "get_table_schema", new=AsyncMock(return_value=SCHEMA)),
            patch.object(database_connections, "existing_tables", new=AsyncMock(return_value={"purchase_record"})),
            patch.object(mcp_lifecycle, "restart_business", new=AsyncMock(return_value=dict(RESTART_OK))),
        ]
        for item in patches:
            item.start()
            self.addCleanup(item.stop)
        self.client = TestClient(app, raise_server_exceptions=False)

    def create(self, ops, **extra):
        return self.client.post("/api/database-connections/onto_material/interfaces",
                                json={"table": "purchase_record", "ops": ops, **extra})


class ListApiCase(ApiCase):
    def test_empty_list(self):
        r = self.client.get("/api/database-connections/onto_material/interfaces")
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertEqual(body["connection"], "onto_material")
        self.assertEqual(body["interfaces"], [])

    def test_list_after_create(self):
        self.create([{"op": "query"}])
        r = self.client.get("/api/database-connections/onto_material/interfaces")
        self.assertEqual(r.status_code, 200)
        item = r.json()["interfaces"][0]
        self.assertEqual(item["name"], "query_purchase_record")
        self.assertEqual(item["tables"], ["purchase_record"])
        self.assertNotIn("missing_tables", item)

    def test_unknown_connection_404(self):
        with patch.object(database_connections, "find_connection",
                          side_effect=NotFoundError("数据库连接不存在：nope")):
            r = self.client.get("/api/database-connections/nope/interfaces")
        self.assertEqual(r.status_code, 404)
        self.assertEqual(set(r.json()), {"code", "message", "detail"})

    def test_corrupted_file_500(self):
        path = Path(service.INTERFACES_FILE)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("tools: [{name: x\n", encoding="utf-8")
        r = self.client.get("/api/database-connections/onto_material/interfaces")
        self.assertEqual(r.status_code, 500)
        self.assertIn("无法解析", r.json()["message"])


class PreviewApiCase(ApiCase):
    def test_preview_ok(self):
        r = self.client.post("/api/database-connections/onto_material/interfaces/preview",
                             json={"table": "purchase_record", "ops": [{"op": "query"}]})
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertEqual(body["conflicts"], [])
        self.assertEqual(body["tools"][0]["name"], "query_purchase_record")
        self.assertIn("inputSchema", body["tools"][0])
        self.assertFalse(Path(service.INTERFACES_FILE).exists())

    def test_preview_reports_conflict(self):
        self.create([{"op": "query"}])
        r = self.client.post("/api/database-connections/onto_material/interfaces/preview",
                             json={"table": "purchase_record", "ops": [{"op": "query"}]})
        self.assertEqual(r.json()["conflicts"], ["query_purchase_record"])

    def test_preview_duplicate_op_400(self):
        r = self.client.post("/api/database-connections/onto_material/interfaces/preview",
                             json={"table": "purchase_record", "ops": [{"op": "query"}, {"op": "query"}]})
        self.assertEqual(r.status_code, 400)
        self.assertIn("重复的操作", r.json()["message"])

    def test_preview_missing_table_404(self):
        with patch.object(database_connections, "get_table_schema",
                          new=AsyncMock(side_effect=NotFoundError("数据表不存在：x"))):
            r = self.client.post("/api/database-connections/onto_material/interfaces/preview",
                                 json={"table": "x", "ops": [{"op": "query"}]})
        self.assertEqual(r.status_code, 404)

    def test_preview_missing_table_field_400(self):
        r = self.client.post("/api/database-connections/onto_material/interfaces/preview",
                             json={"ops": [{"op": "query"}]})
        self.assertEqual(r.status_code, 400)
        self.assertIn("数据表", r.json()["message"])


class CreateApiCase(ApiCase):
    def test_create_ok_and_restart_reported(self):
        r = self.create([{"op": "query"}, {"op": "create"}])
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertEqual(sorted(body["created"]), ["create_purchase_record", "query_purchase_record"])
        self.assertEqual(body["total"], 2)
        self.assertTrue(body["restart"]["running"])
        self.assertEqual(set(body), {"created", "updated", "total", "restart"})

    def test_conflict_409_without_overwrite(self):
        self.create([{"op": "query"}])
        r = self.create([{"op": "query"}])
        self.assertEqual(r.status_code, 409)
        self.assertIn("overwrite=true", r.json()["message"])

    def test_overwrite_updates(self):
        self.create([{"op": "query"}])
        r = self.create([{"op": "query"}], overwrite=True)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["updated"], ["query_purchase_record"])

    def test_restart_failure_keeps_file_and_reports(self):
        failed = {"service": "business", "running": False, "message": "接口已写入，但 business-mcp 重启失败：超时"}
        with patch.object(mcp_lifecycle, "restart_business", new=AsyncMock(return_value=failed)):
            r = self.create([{"op": "query"}])
        self.assertEqual(r.status_code, 200)
        self.assertFalse(r.json()["restart"]["running"])
        self.assertEqual(len(service.read_all()), 1)

    def test_view_write_400(self):
        with patch.object(database_connections, "get_table_schema",
                          new=AsyncMock(return_value={**SCHEMA, "type": "VIEW"})):
            r = self.create([{"op": "delete"}])
        self.assertEqual(r.status_code, 400)
        self.assertIn("视图", r.json()["message"])


class DeleteRegenerateApiCase(ApiCase):
    def setUp(self):
        super().setUp()
        self.create([{"op": "query"}])

    def test_delete_ok(self):
        r = self.client.delete("/api/database-connections/onto_material/interfaces/query_purchase_record")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["removed"], "query_purchase_record")
        self.assertEqual(r.json()["total"], 0)

    def test_delete_missing_404(self):
        r = self.client.delete("/api/database-connections/onto_material/interfaces/nope")
        self.assertEqual(r.status_code, 404)

    def test_regenerate_ok(self):
        r = self.client.post(
            "/api/database-connections/onto_material/interfaces/query_purchase_record/regenerate")
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertEqual(body["interface"]["name"], "query_purchase_record")
        self.assertTrue(body["interface"]["updated_at"])
        self.assertTrue(body["restart"]["running"])

    def test_regenerate_missing_column_400(self):
        shrunk = {**SCHEMA, "columns": [COLUMNS[1]]}
        with patch.object(database_connections, "get_table_schema", new=AsyncMock(return_value=shrunk)):
            r = self.client.post(
                "/api/database-connections/onto_material/interfaces/query_purchase_record/regenerate")
        self.assertEqual(r.status_code, 400)
        self.assertIn("列不存在", r.json()["message"])


class SummaryApiCase(ApiCase):
    def test_summary_empty(self):
        r = self.client.get("/api/database-interfaces/summary")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json(), {"connections": []})

    def test_summary_counts(self):
        self.create([{"op": "query"}, {"op": "update"}])
        r = self.client.get("/api/database-interfaces/summary")
        item = r.json()["connections"][0]
        self.assertEqual(item["total"], 2)
        self.assertEqual(item["by_op"]["query"], 1)
        self.assertEqual(item["by_op"]["update"], 1)

    def test_summary_corrupted_500(self):
        path = Path(service.INTERFACES_FILE)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("tools: [\n", encoding="utf-8")
        self.assertEqual(self.client.get("/api/database-interfaces/summary").status_code, 500)


class CustomSqlApiCase(ApiCase):
    def test_validate_ok(self):
        r = self.client.post("/api/database-connections/onto_material/sql/validate", json={
            "tables": ["purchase_record"],
            "statement": "SELECT * FROM purchase_record WHERE purchaseOrderId = :id",
        })
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["params"], ["id"])

    def test_validate_rejected_400(self):
        r = self.client.post("/api/database-connections/onto_material/sql/validate", json={
            "tables": ["purchase_record"],
            "statement": "DELETE FROM purchase_record",
        })
        self.assertEqual(r.status_code, 400)
        self.assertIn("SELECT", r.json()["message"])

    def test_probe_requires_sample_values_400(self):
        r = self.client.post("/api/database-connections/onto_material/sql/probe", json={
            "tables": ["purchase_record"],
            "statement": "SELECT * FROM purchase_record WHERE purchaseOrderId = :id",
            "params": [{"name": "id", "type": "string", "required": True}],
        })
        self.assertEqual(r.status_code, 400)
        self.assertIn("示例值", r.json()["message"])

    def test_probe_ok(self):
        probed = [{"name": "qty", "type_code": 3}]
        with patch.object(database_connections, "probe_columns", new=AsyncMock(return_value=probed)):
            r = self.client.post("/api/database-connections/onto_material/sql/probe", json={
                "tables": ["purchase_record"],
                "statement": "SELECT arrivalQuantity AS qty FROM purchase_record WHERE purchaseOrderId = :id",
                "params": [{"name": "id", "type": "string", "required": True}],
                "sample_values": {"id": "PO-1"},
            })
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["columns"], [{"name": "qty", "type": "integer"}])

    def test_custom_mode_disabled_400(self):
        with patch.object(database_connections, "find_connection",
                          return_value=make_conn(allow_custom_sql=False)):
            r = self.client.post("/api/database-connections/onto_material/sql/validate", json={
                "tables": ["purchase_record"], "statement": "SELECT 1 FROM purchase_record",
            })
        self.assertEqual(r.status_code, 400)
        self.assertIn("允许自定义 SQL", r.json()["message"])


class GenerateSqlApiCase(ApiCase):
    BODY = {"tables": ["purchase_record"], "description": "按原材料汇总数量"}

    def test_not_configured_503(self):
        with patch.object(sql_generate, "llm_text", new=AsyncMock(return_value=(None, None))):
            r = self.client.post("/api/database-connections/onto_material/sql/generate", json=self.BODY)
        self.assertEqual(r.status_code, 503)
        self.assertIn("未配置", r.json()["message"])

    def test_timeout_504(self):
        with patch.object(sql_generate, "llm_text", new=AsyncMock(side_effect=asyncio.TimeoutError())):
            r = self.client.post("/api/database-connections/onto_material/sql/generate", json=self.BODY)
        self.assertEqual(r.status_code, 504)

    def test_empty_description_400(self):
        r = self.client.post("/api/database-connections/onto_material/sql/generate",
                             json={"tables": ["purchase_record"], "description": "  "})
        self.assertEqual(r.status_code, 400)

    def test_generate_ok(self):
        statement = "SELECT rawMaterialName FROM purchase_record LIMIT 10"
        with patch.object(sql_generate, "llm_text", new=AsyncMock(return_value=(statement, statement))):
            r = self.client.post("/api/database-connections/onto_material/sql/generate", json=self.BODY)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["statement"], statement)
        self.assertEqual(r.json()["warnings"], [])

    def test_invalid_generation_retried_then_warned(self):
        bad = "DELETE FROM purchase_record"
        with patch.object(sql_generate, "llm_text", new=AsyncMock(return_value=(bad, bad))):
            r = self.client.post("/api/database-connections/onto_material/sql/generate", json=self.BODY)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["statement"], bad)
        self.assertTrue(any("未通过校验" in item for item in r.json()["warnings"]))

    def test_invalid_then_valid_retry_warns_once(self):
        bad = "SELECT * FROM secret"
        good = "SELECT rawMaterialName FROM purchase_record LIMIT 5"
        with patch.object(sql_generate, "llm_text", new=AsyncMock(side_effect=[(bad, bad), (good, good)])):
            r = self.client.post("/api/database-connections/onto_material/sql/generate", json=self.BODY)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["statement"], good)
        self.assertTrue(any("已自动重试一次" in item for item in r.json()["warnings"]))


class CustomSqlInterfaceApiCase(ApiCase):
    """自定义 SQL 接口的生成/保存：**不传 ``table`` 也必须通过**。

    回归背景（2026-12-08 审计）：``preview_interfaces`` / ``create_interfaces`` 曾在进入
    表/自定义分流前无条件要求 ``table`` 并读单表结构，前端自定义分支的载荷（只有 ``ops``）
    因此恒定 400「请先选择数据表」——自定义 SQL 接口在设计器里完全不可用。
    """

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

    def test_preview_custom_only_does_not_read_table_schema(self):
        get_schema = AsyncMock(return_value=SCHEMA)
        with patch.object(database_connections, "get_table_schema", new=get_schema):
            r = self.client.post("/api/database-connections/onto_material/interfaces/preview",
                                 json={"ops": [self.op()]})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["tools"][0]["name"], "query_summary")
        self.assertEqual(r.json()["conflicts"], [])
        get_schema.assert_not_awaited()

    def test_create_custom_only_without_table(self):
        r = self.client.post("/api/database-connections/onto_material/interfaces",
                             json={"ops": [self.op()]})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["created"], ["query_summary"])
        listed = self.client.get("/api/database-connections/onto_material/interfaces").json()["interfaces"]
        self.assertEqual([item["name"] for item in listed], ["query_summary"])
        # 自定义接口没有单表：涉及表统一从 sql.tables 取（与表型同一个投影口径）
        self.assertEqual(listed[0]["tables"], ["purchase_record"])
        self.assertNotIn("missing_tables", listed[0])
        self.assertEqual(listed[0]["param_count"], 1)
        self.assertEqual(listed[0]["output_count"], 2)

    def test_probe_accepts_trailing_semicolon(self):
        """用户习惯在末尾写分号：探测必须能过，且送给驱动的语句不能带分号。

        回归背景（2026-12-10）：探测把语句包成 ``SELECT * FROM (<statement>) AS _probe LIMIT 0``，
        内层多一个分号就是 MySQL 1064（``near ') AS _probe LIMIT 0'``），用户看到"无法探测"。
        """
        columns = [{"name": "raw_material_id", "type_code": 253},
                   {"name": "total_purchase_quantity", "type_code": 246}]
        probe = AsyncMock(return_value=columns)
        statement = ("SELECT raw_material_id, SUM(arrival_quantity) AS total_purchase_quantity "
                     "FROM purchase_record GROUP BY raw_material_id LIMIT 1000;")
        with patch.object(database_connections, "probe_columns", new=probe):
            r = self.client.post("/api/database-connections/onto_material/sql/probe",
                                 json={"tables": ["purchase_record"], "statement": statement, "params": []})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual([item["name"] for item in r.json()["columns"]],
                         ["raw_material_id", "total_purchase_quantity"])
        executed = probe.await_args.args[1]
        self.assertFalse(executed.rstrip().endswith(";"), executed)

    def test_probe_optional_param_without_sample_value_binds_null(self):
        """非必填参数不给示例值也能探测：按 NULL 绑定（与运行期 optional 口径一致）。"""
        probe = AsyncMock(return_value=[{"name": "raw_material_id", "type_code": 253}])
        statement = ("SELECT raw_material_id FROM purchase_record "
                     "WHERE (:s IS NULL OR unit = :s) LIMIT 10")
        with patch.object(database_connections, "probe_columns", new=probe):
            r = self.client.post("/api/database-connections/onto_material/sql/probe",
                                 json={"tables": ["purchase_record"], "statement": statement,
                                       "params": [{"name": "s", "type": "string"}]})
        self.assertEqual(r.status_code, 200, r.text)
        executed, bound = probe.await_args.args[1], probe.await_args.args[2]
        self.assertEqual(executed.count("%s"), 2)
        self.assertEqual(list(bound), [None, None])

    def test_probe_required_param_without_sample_value_400(self):
        """必填参数没有示例值：探测无从绑定，必须明确报 400 并指出是哪个参数。"""
        statement = "SELECT raw_material_id FROM purchase_record WHERE unit = :s LIMIT 10"
        r = self.client.post("/api/database-connections/onto_material/sql/probe",
                             json={"tables": ["purchase_record"], "statement": statement,
                                   "params": [{"name": "s", "type": "string", "required": True}]})
        self.assertEqual(r.status_code, 400, r.text)
        self.assertIn("s", r.json()["message"])
        self.assertIn("示例值", r.json()["message"])

    def test_create_stores_statement_without_trailing_semicolon(self):
        """落盘也要规范化：存量接口由 business-mcp 包裹执行，落个分号进去就是 1064。"""
        r = self.client.post("/api/database-connections/onto_material/interfaces",
                             json={"ops": [self.op(
                                 statement="SELECT raw_material_id FROM purchase_record LIMIT 10;",
                                 sql_params=[])]})
        self.assertEqual(r.status_code, 200, r.text)
        stored = service.read_all()[0]["sql"]["statement"]
        self.assertEqual(stored, "SELECT raw_material_id FROM purchase_record LIMIT 10")

    def test_table_mode_still_requires_table(self):
        r = self.client.post("/api/database-connections/onto_material/interfaces/preview",
                             json={"ops": [{"op": "query"}]})
        self.assertEqual(r.status_code, 400)
        self.assertIn("请先选择数据表", r.json()["message"])

    def test_mixed_ops_need_table(self):
        """表模式 + 自定义混排时仍要选表（表分支依赖表结构）。"""
        r = self.client.post("/api/database-connections/onto_material/interfaces/preview",
                             json={"ops": [{"op": "query"}, self.op()]})
        self.assertEqual(r.status_code, 400)
        self.assertIn("请先选择数据表", r.json()["message"])


class TransactionScriptApiCase(ApiCase):
    """事务接口（``mode: script``）的端点契约（016 T017）。

    与自定义 SQL 同一口径：**不传 ``table``**，也不读单表结构；创建期校验全部落在
    400 文案里，失败不得落盘。
    """

    def op(self, **over):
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

    def test_preview_script_only_does_not_read_table_schema(self):
        get_schema = AsyncMock(return_value=SCHEMA)
        with patch.object(database_connections, "get_table_schema", new=get_schema):
            r = self.client.post("/api/database-connections/onto_material/interfaces/preview",
                                 json={"ops": [self.op()]})
        self.assertEqual(r.status_code, 200, r.text)
        tool = r.json()["tools"][0]
        self.assertEqual(tool["name"], "tx_confirm_arrival")
        self.assertEqual(tool["sql"]["mode"], "script")
        self.assertEqual(tool["sql"]["steps"][0]["expect_affected"], 1)
        get_schema.assert_not_awaited()

    def test_create_script_only_without_table(self):
        r = self.client.post("/api/database-connections/onto_material/interfaces",
                             json={"ops": [self.op()]})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["created"], ["tx_confirm_arrival"])
        self.assertEqual(len(service.read_all()), 1)

    def test_create_validation_error_400_with_step_index(self):
        r = self.client.post("/api/database-connections/onto_material/interfaces", json={
            "ops": [self.op(steps=[{"op": "update",
                                    "statement": "UPDATE purchase_record SET arrivalQuantity = 1"}])]})
        self.assertEqual(r.status_code, 400, r.text)
        self.assertIn("第 1 步", r.json()["message"])
        self.assertIn("期望影响行数", r.json()["message"])
        self.assertFalse(Path(service.INTERFACES_FILE).exists())

    def test_create_script_conflict_409(self):
        self.create([self.op()])
        r = self.create([self.op()])
        self.assertEqual(r.status_code, 409)
        self.assertIn("overwrite=true", r.json()["message"])

    def test_create_script_allow_switch_off_400(self):
        with patch.object(database_connections, "find_connection",
                         return_value=make_conn(allow_custom_sql=False)):
            r = self.create([self.op()])
        self.assertEqual(r.status_code, 400)
        self.assertIn("允许自定义 SQL", r.json()["message"])

    def test_create_script_unknown_connection_404(self):
        with patch.object(database_connections, "find_connection",
                         side_effect=NotFoundError("数据库连接不存在：nope")):
            r = self.client.post("/api/database-connections/nope/interfaces",
                                 json={"ops": [self.op()]})
        self.assertEqual(r.status_code, 404)

    def test_list_exposes_mode_and_steps(self):
        self.create([self.op()])
        item = self.client.get(
            "/api/database-connections/onto_material/interfaces").json()["interfaces"][0]
        self.assertEqual(item["mode"], "script")
        self.assertEqual(item["steps"][0]["op"], "update")
        self.assertEqual(item["output_count"], 1)

    def test_list_omits_steps_for_table_and_custom(self):
        self.create([{"op": "query", "tool_name": "query_a"}, self.op()])
        items = {item["name"]: item for item in self.client.get(
            "/api/database-connections/onto_material/interfaces").json()["interfaces"]}
        self.assertEqual(items["query_a"]["mode"], "table")
        self.assertNotIn("steps", items["query_a"])
        self.assertEqual(items["tx_confirm_arrival"]["mode"], "script")

    def test_summary_by_mode_and_total_identity(self):
        self.create([{"op": "query", "tool_name": "query_a"}, self.op()])
        item = self.client.get("/api/database-interfaces/summary").json()["connections"][0]
        self.assertEqual(item["total"], 2)
        self.assertEqual(item["by_mode"], {"table": 1, "custom": 0, "script": 1})
        self.assertEqual(sum(item["by_mode"].values()), item["total"])
        self.assertEqual(item["by_op"]["query"], 1)

    def test_delete_script_keeps_other_modes_intact(self):
        """删除事务接口不影响同连接的表/自定义接口与计数口径（US5）。"""
        custom = {
            "op": "query", "mode": "custom", "tables": ["purchase_record"],
            "statement": "SELECT purchaseOrderId FROM purchase_record LIMIT 10",
            "output_columns": [{"name": "purchaseOrderId", "type": "string"}],
            "tool_name": "query_summary",
        }
        self.create([{"op": "query", "tool_name": "query_a"}, custom, self.op()])
        self.assertEqual(self.summary()["by_mode"], {"table": 1, "custom": 1, "script": 1})

        r = self.client.delete(
            "/api/database-connections/onto_material/interfaces/tx_confirm_arrival")
        self.assertEqual(r.status_code, 200, r.text)

        after = self.summary()
        self.assertEqual(after["total"], 2)
        self.assertEqual(after["by_mode"], {"table": 1, "custom": 1, "script": 0})
        self.assertEqual(after["by_op"], {"query": 1, "create": 0, "update": 0, "delete": 0})
        self.assertEqual(sorted(item["name"] for item in self.client.get(
            "/api/database-connections/onto_material/interfaces").json()["interfaces"]),
            ["query_a", "query_summary"])

    def test_write_failure_returns_500_and_keeps_old_file(self):
        """落盘失败（磁盘/权限）→ 500，旧清单保持原样（原子替换失败不产生半写）。"""
        self.create([{"op": "query", "tool_name": "query_a"}])
        path = Path(service.INTERFACES_FILE)
        before = path.read_text(encoding="utf-8")

        with patch.object(service.fs_store, "write_yaml", side_effect=OSError("disk full")):
            r = self.client.post("/api/database-connections/onto_material/interfaces",
                                 json={"ops": [self.op()]})

        self.assertEqual(r.status_code, 500, r.text)
        self.assertEqual(path.read_text(encoding="utf-8"), before)

    def summary(self) -> dict:
        return self.client.get("/api/database-interfaces/summary").json()["connections"][0]

    def test_regenerate_script_400(self):
        self.create([self.op()])
        r = self.client.post(
            "/api/database-connections/onto_material/interfaces/tx_confirm_arrival/regenerate")
        self.assertEqual(r.status_code, 400)
        self.assertIn("不支持重新生成", r.json()["message"])


class ConnectionCascadeCase(unittest.TestCase):
    """连接改名/删除的级联（FR-011）：走真实 service 路径，只把两个清单文件重定向。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        root = Path(self._tmp.name)
        self._patches = [
            patch.object(service, "INTERFACES_FILE", root / "business_interfaces" / "interfaces.yaml"),
            patch.object(database_connections, "CONNECTIONS_FILE", root / "database" / "connections.json"),
            patch.object(mcp_lifecycle, "restart_business", new=AsyncMock(return_value=dict(RESTART_OK))),
        ]
        for item in self._patches:
            item.start()
            self.addCleanup(item.stop)

        from repositories import fs_store
        fs_store.write_json(Path(database_connections.CONNECTIONS_FILE), [{
            "name": "onto_material", "db_type": "mysql", "host": "h", "port": 3306,
            "username": "u", "password": "p", "database": "onto_material",
            "allow_custom_sql": True,
            "created_at": "2026-12-06T00:00:00+00:00", "updated_at": "2026-12-06T00:00:00+00:00",
        }])
        service._write_all([
            {"name": "query_purchase_record", "title": "查询", "sql": {"connection": "onto_material",
                                                                     "op": "query", "table": "purchase_record"}},
            {"name": "query_inventory", "title": "查询库存", "sql": {"connection": "other",
                                                                   "op": "query", "table": "inventory"}},
        ])
        self.client = TestClient(app, raise_server_exceptions=False)

    def test_rename_connection_cascades_without_restart(self):
        r = self.client.put("/api/database-connections/onto_material",
                            json={"name": "onto_new", "host": "h", "port": 3306,
                                  "username": "u", "password": "", "database": "onto_material"})
        self.assertEqual(r.status_code, 200)
        stored = {tool["name"]: tool["sql"]["connection"] for tool in service.read_all()}
        self.assertEqual(stored["query_purchase_record"], "onto_new")
        self.assertEqual(stored["query_inventory"], "other")
        mcp_lifecycle.restart_business.assert_not_awaited()

    def test_delete_connection_cascades_and_restarts(self):
        r = self.client.delete("/api/database-connections/onto_material")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["interfaces_removed"], 1)
        self.assertTrue(r.json()["restart"]["running"])
        self.assertEqual([tool["name"] for tool in service.read_all()], ["query_inventory"])

    def test_delete_connection_without_interfaces_skips_restart(self):
        self.client.delete("/api/database-connections/onto_material")
        mcp_lifecycle.restart_business.reset_mock()
        r = self.client.delete("/api/database-connections/onto_material")
        self.assertEqual(r.status_code, 404)
        mcp_lifecycle.restart_business.assert_not_awaited()


class RestartApiCase(ApiCase):
    def test_restart_ok(self):
        with patch.object(mcp_lifecycle, "restart",
                          new=AsyncMock(return_value={"service": "business", "running": True, "message": "ok"})):
            r = self.client.post("/api/mcp/business/restart")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json(), {"message": "ok", "running": True, "container": "optonto-business-mcp"})

    def test_whitelist_out_404(self):
        r = self.client.post("/api/mcp/published/restart")
        self.assertEqual(r.status_code, 404)

    def test_container_missing_404(self):
        with patch.object(mcp_lifecycle, "restart",
                          new=AsyncMock(side_effect=NotFoundError("容器 optonto-business-mcp 不存在"))):
            r = self.client.post("/api/mcp/business/restart")
        self.assertEqual(r.status_code, 404)
        self.assertIn("不存在", r.json()["message"])

    def test_ready_timeout_504(self):
        from errors import UpstreamTimeoutError
        with patch.object(mcp_lifecycle, "restart",
                          new=AsyncMock(side_effect=UpstreamTimeoutError("optonto-business-mcp", "未就绪"))):
            r = self.client.post("/api/mcp/business/restart")
        self.assertEqual(r.status_code, 504)
        self.assertIn("未就绪", r.json()["message"])


if __name__ == "__main__":
    unittest.main()
