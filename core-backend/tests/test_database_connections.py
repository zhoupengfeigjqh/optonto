"""数据库配置（数据引擎 → 数据库配置）契约测试。

覆盖：8 个端点的正常/异常/边界、密码只进不出、名称与端口校验、错误分类、
并发（同名创建只成功一次 / 并发修改后写者胜出）、超时兜底、清单损坏降级。

MySQL 全部打桩（章程 III：外部网络 MUST 打桩）；落盘重定向到临时目录，
不触碰真实 ``.data/database``。单条命令复现：
    cd core-backend && python -m unittest tests.test_database_connections -v
"""

import asyncio
import json
import sys
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient  # noqa: E402

from errors import (  # noqa: E402
    ConflictError,
    InvalidInputError,
    NotFoundError,
    ServiceUnavailableError,
    UpstreamTimeoutError,
    UpstreamUnavailableError,
)
from main import app  # noqa: E402
from repositories import mysql_client  # noqa: E402
from services import database_connections as service  # noqa: E402

BASE = {
    "db_type": "mysql",
    "name": "生产库",
    "host": "10.0.0.12",
    "port": 3306,
    "username": "readonly",
    "password": "p@ss",
    "database": "onto_material",
}


class ApiCase(unittest.TestCase):
    """公共夹具：临时清单文件 + 全局异常处理器生效的 TestClient。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self._origin = service.CONNECTIONS_FILE
        service.CONNECTIONS_FILE = Path(self._tmp.name) / "connections.json"
        self.addCleanup(lambda: setattr(service, "CONNECTIONS_FILE", self._origin))
        self.client = TestClient(app, raise_server_exceptions=False)

    def _create(self, **over):
        body = {**BASE, **over}
        return self.client.post("/api/database-connections", json=body)

    def _raw(self):
        return json.loads(Path(service.CONNECTIONS_FILE).read_text(encoding="utf-8"))


class ListAndCreateCase(ApiCase):
    def test_list_empty_returns_array(self):
        r = self.client.get("/api/database-connections")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json(), [])

    def test_create_success_returns_public_view_without_password(self):
        with patch.object(mysql_client, "verify_database") as verify:
            r = self._create()
        self.assertEqual(r.status_code, 201)
        body = r.json()
        self.assertEqual(body["name"], "生产库")
        self.assertEqual(body["database"], "onto_material")
        self.assertEqual(body["port"], 3306)
        self.assertNotIn("password", body)
        self.assertTrue(body["created_at"])
        verify.assert_called_once()
        self.assertNotIn("password", r.text)

    def test_create_persists_password_verbatim(self):
        special = 'p@ss "quoted" 中文'
        with patch.object(mysql_client, "verify_database"):
            r = self._create(password=special)
        self.assertEqual(r.status_code, 201)
        self.assertEqual(self._raw()[0]["password"], special)

    def test_list_sorted_by_created_at(self):
        with patch.object(mysql_client, "verify_database"):
            self._create(name="后建")
            self._create(name="先建")
        rows = self.client.get("/api/database-connections").json()
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows, sorted(rows, key=lambda item: item["created_at"]))

    def test_create_rejects_missing_and_invalid_fields(self):
        cases = [
            {"name": ""},
            {"name": "x" * 65},
            {"name": "bad/slash"},
            {"name": "bad\\slash"},
            {"host": ""},
            {"username": ""},
            {"database": ""},
            {"password": ""},
            {"port": 0},
            {"port": 70000},
            {"port": "abc"},
            {"db_type": "oracle"},
        ]
        for over in cases:
            with self.subTest(over=over), patch.object(mysql_client, "verify_database"):
                r = self._create(**over)
                self.assertEqual(r.status_code, 400, msg=r.text)
                body = r.json()
                self.assertIn("message", body)
                self.assertTrue(body["message"])

    def test_create_duplicate_name_conflicts_after_strip(self):
        with patch.object(mysql_client, "verify_database"):
            self.assertEqual(self._create().status_code, 201)
            r = self._create(name="  生产库  ")
        self.assertEqual(r.status_code, 400)
        self.assertIn("已存在", r.json()["message"])

    def test_create_maps_auth_failure_to_400(self):
        with patch.object(mysql_client, "verify_database", side_effect=InvalidInputError(
                "数据库认证失败：用户名或密码错误，或该用户无权访问该库")):
            r = self._create()
        self.assertEqual(r.status_code, 400)
        self.assertIn("认证失败", r.json()["message"])
        self.assertNotIn("p@ss", r.text)

    def test_create_maps_unreachable_to_502(self):
        with patch.object(mysql_client, "verify_database", side_effect=UpstreamUnavailableError("数据库", "10.0.0.12:3306")):
            r = self._create()
        self.assertEqual(r.status_code, 502)
        self.assertIn("不可达", r.json()["message"])

    def test_create_unknown_database_to_400(self):
        with patch.object(mysql_client, "verify_database", side_effect=InvalidInputError("目标数据库不存在：onto_material")):
            r = self._create()
        self.assertEqual(r.status_code, 400)
        self.assertIn("目标数据库不存在", r.json()["message"])


class ProbeCase(ApiCase):
    def test_probe_returns_databases(self):
        with patch.object(mysql_client, "list_databases", return_value=["mes", "onto_material"]) as probe:
            r = self.client.post("/api/database-connections/probe", json={
                "db_type": "mysql", "host": "10.0.0.12", "port": 3306,
                "username": "readonly", "password": "p@ss",
            })
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["databases"], ["mes", "onto_material"])
        probe.assert_called_once()
        self.assertEqual(probe.call_args.kwargs["password"], "p@ss")

    def test_probe_rejects_missing_password(self):
        r = self.client.post("/api/database-connections/probe", json={
            "db_type": "mysql", "host": "10.0.0.12", "port": 3306, "username": "readonly",
        })
        self.assertEqual(r.status_code, 400)

    def test_list_databases_filters_system_schemas(self):
        rows = [("mysql",), ("information_schema",), ("mes",), ("performance_schema",), ("sys",), ("onto_material",)]
        with patch.object(mysql_client, "_query", return_value=rows):
            self.assertEqual(mysql_client.list_databases(
                host="h", port=3306, username="u", password="p"), ["mes", "onto_material"])


class TablesCase(ApiCase):
    def setUp(self):
        super().setUp()
        with patch.object(mysql_client, "verify_database"):
            self._create()

    def test_tables_passthrough(self):
        payload = {"database": "onto_material", "tables": [
            {"name": "purchase_order", "type": "BASE TABLE", "comment": "采购订单"},
            {"name": "v_summary", "type": "VIEW", "comment": ""},
        ]}
        with patch.object(mysql_client, "list_tables", return_value=payload["tables"]):
            r = self.client.get("/api/database-connections/%E7%94%9F%E4%BA%A7%E5%BA%93/tables")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json(), payload)

    def test_tables_unknown_connection_404(self):
        r = self.client.get("/api/database-connections/不存在/tables")
        self.assertEqual(r.status_code, 404)
        self.assertIn("不存在", r.json()["message"])

    def test_schema_passthrough(self):
        schema = {
            "database": "onto_material", "table": "purchase_order", "type": "BASE TABLE", "comment": "采购订单",
            "columns": [{"name": "id", "data_type": "bigint", "column_type": "bigint unsigned", "nullable": False,
                         "column_default": None, "column_key": "PRI", "auto_increment": True,
                         "comment": "主键", "position": 1}],
            "indexes": [{"name": "PRIMARY", "unique": True, "columns": ["id"]}],
            "ddl": "CREATE TABLE `purchase_order` (`id` bigint unsigned NOT NULL AUTO_INCREMENT)",
        }
        with patch.object(mysql_client, "table_schema", return_value=schema):
            r = self.client.get("/api/database-connections/%E7%94%9F%E4%BA%A7%E5%BA%93/tables/purchase_order/schema")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json(), schema)

    def test_schema_unknown_table_404(self):
        with patch.object(mysql_client, "table_schema", side_effect=NotFoundError("数据表不存在：t_x")):
            r = self.client.get("/api/database-connections/%E7%94%9F%E4%BA%A7%E5%BA%93/tables/t_x/schema")
        self.assertEqual(r.status_code, 404)
        self.assertIn("数据表不存在", r.json()["message"])

    def test_schema_unreachable_502(self):
        with patch.object(mysql_client, "table_schema", side_effect=UpstreamUnavailableError("数据库", "h:3306")):
            r = self.client.get("/api/database-connections/%E7%94%9F%E4%BA%A7%E5%BA%93/tables/t/schema")
        self.assertEqual(r.status_code, 502)


class TableSchemaMappingCase(unittest.TestCase):
    """repository 层元数据 → 契约字段的映射（字段顺序 / 主键 / 自增 / 索引聚合 / DDL）。"""

    def test_maps_columns_indexes_and_ddl(self):
        tables_row = ("purchase_order", "BASE TABLE", "采购订单")
        columns_rows = [
            ("id", "bigint", "bigint unsigned", "NO", None, "PRI", "auto_increment", "主键", 1),
            ("order_no", "varchar", "varchar(64)", "NO", "", "UNI", "", "单号", 2),
            ("memo", "text", "text", "YES", None, "", "", "", 3),
        ]
        stats_rows = [
            ("PRIMARY", 0, 1, "id"),
            ("uk_order_no", 0, 1, "order_no"),
            ("idx_pair", 1, 1, "order_no"),
            ("idx_pair", 1, 2, "memo"),
        ]
        ddl_rows = [("purchase_order", "CREATE TABLE `purchase_order` (...)")]
        with patch.object(mysql_client, "_query", side_effect=[
            tables_row, columns_rows, stats_rows, ddl_rows,
        ]):
            schema = mysql_client.table_schema(
                host="h", port=3306, username="u", password="p",
                database="onto_material", table="purchase_order",
            )
        self.assertEqual([c["name"] for c in schema["columns"]], ["id", "order_no", "memo"])
        self.assertEqual(schema["columns"][0]["column_key"], "PRI")
        self.assertTrue(schema["columns"][0]["auto_increment"])
        self.assertFalse(schema["columns"][0]["nullable"])
        self.assertTrue(schema["columns"][2]["nullable"])
        self.assertEqual(schema["columns"][1]["column_default"], "")
        self.assertEqual([i["name"] for i in schema["indexes"]], ["PRIMARY", "uk_order_no", "idx_pair"])
        self.assertEqual(schema["indexes"][2]["columns"], ["order_no", "memo"])
        self.assertFalse(schema["indexes"][2]["unique"])
        self.assertIn("CREATE TABLE", schema["ddl"])
        self.assertEqual(schema["type"], "BASE TABLE")
        self.assertEqual(schema["comment"], "采购订单")

    def test_table_not_in_whitelist_is_404(self):
        with patch.object(mysql_client, "_query", side_effect=[None]):
            with self.assertRaises(NotFoundError):
                mysql_client.table_schema(host="h", port=3306, username="u", password="p",
                                          database="d", table="missing")

    def test_identifier_quoting_doubles_backticks(self):
        self.assertEqual(mysql_client._quote_identifier("a`b"), "`a``b`")


class UpdateAndDeleteCase(ApiCase):
    def setUp(self):
        super().setUp()
        with patch.object(mysql_client, "verify_database"):
            self._create()

    def test_rename_only_skips_verification(self):
        with patch.object(mysql_client, "verify_database") as verify:
            r = self.client.put("/api/database-connections/%E7%94%9F%E4%BA%A7%E5%BA%93", json={**BASE, "name": "改名后"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["name"], "改名后")
        verify.assert_not_called()
        self.assertEqual([row["name"] for row in self.client.get("/api/database-connections").json()], ["改名后"])

    def test_rename_keeps_created_at_and_updates_stamp(self):
        before = self.client.get("/api/database-connections").json()[0]
        with patch.object(mysql_client, "verify_database"):
            after = self.client.put("/api/database-connections/%E7%94%9F%E4%BA%A7%E5%BA%93", json={**BASE, "name": "新名"}).json()
        self.assertEqual(after["created_at"], before["created_at"])
        self.assertGreaterEqual(after["updated_at"], before["updated_at"])

    def test_update_with_empty_password_keeps_stored_one(self):
        with patch.object(mysql_client, "verify_database") as verify:
            r = self.client.put("/api/database-connections/%E7%94%9F%E4%BA%A7%E5%BA%93", json={**BASE, "password": ""})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self._raw()[0]["password"], "p@ss")
        verify.assert_not_called()

    def test_update_changed_port_verifies_and_keeps_old_on_failure(self):
        with patch.object(mysql_client, "verify_database", side_effect=InvalidInputError("数据库认证失败")):
            r = self.client.put("/api/database-connections/%E7%94%9F%E4%BA%A7%E5%BA%93", json={**BASE, "port": 3307})
        self.assertEqual(r.status_code, 400)
        self.assertEqual(self._raw()[0]["port"], 3306)

    def test_update_duplicate_name_conflicts(self):
        with patch.object(mysql_client, "verify_database"):
            self._create(name="另一个")
            r = self.client.put("/api/database-connections/另一个", json={**BASE, "name": "生产库"})
        self.assertEqual(r.status_code, 400)
        self.assertIn("已存在", r.json()["message"])

    def test_update_or_delete_missing_404(self):
        self.assertEqual(self.client.put("/api/database-connections/无此连接", json=BASE).status_code, 404)
        self.assertEqual(self.client.delete("/api/database-connections/无此连接").status_code, 404)

    def test_saved_probe_uses_stored_credentials(self):
        with patch.object(mysql_client, "list_databases", return_value=["onto_material"]) as probe:
            r = self.client.post("/api/database-connections/%E7%94%9F%E4%BA%A7%E5%BA%93/probe", json={"password": "ignored"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["databases"], ["onto_material"])
        self.assertEqual(probe.call_args.kwargs["password"], "p@ss")

    def test_delete_removes_entry_and_returns_message(self):
        r = self.client.delete("/api/database-connections/%E7%94%9F%E4%BA%A7%E5%BA%93")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["name"], "生产库")
        self.assertIn("已删除", r.json()["message"])
        self.assertEqual(self.client.get("/api/database-connections").json(), [])


class ConcurrencyCase(ApiCase):
    def test_concurrent_create_same_name_only_one_succeeds(self):
        with patch.object(mysql_client, "verify_database"):
            def post():
                try:
                    return asyncio.run(service.create_connection({**BASE, "name": "同名"}))
                except ConflictError:
                    return "conflict"

            with ThreadPoolExecutor(max_workers=3) as pool:
                results = list(pool.map(lambda _: post(), range(3)))

        self.assertEqual(len([r for r in results if r != "conflict"]), 1)
        self.assertEqual(len(self._raw()), 1)

    def test_concurrent_update_last_write_wins_without_conflict(self):
        with patch.object(mysql_client, "verify_database"):
            self._create()
        barrier = threading.Barrier(2)

        def put(host: str):
            barrier.wait(timeout=5)
            with patch.object(mysql_client, "verify_database"):
                asyncio.run(service.update_connection("生产库", {**BASE, "host": host}))

        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(put, "10.0.0.21"), pool.submit(put, "10.0.0.22")]
            for future in futures:
                future.result()

        rows = self._raw()
        self.assertEqual(len(rows), 1)
        self.assertIn(rows[0]["host"], {"10.0.0.21", "10.0.0.22"})


class ErrorMappingCase(unittest.TestCase):
    class _Fake(Exception):
        def __init__(self, errno=None, message="boom"):
            super().__init__(message)
            self.errno = errno

    def _translate(self, exc):
        with self.assertRaises(Exception) as ctx:
            mysql_client.translate_error(exc, host="h", port=3306, database="d")
        return ctx.exception

    def test_auth_errno_to_invalid_input(self):
        for errno in (1044, 1045):
            with self.subTest(errno=errno):
                err = self._translate(self._Fake(errno))
                self.assertIsInstance(err, InvalidInputError)
                self.assertIn("认证失败", str(err))

    def test_unknown_database_errno(self):
        err = self._translate(self._Fake(1049))
        self.assertIsInstance(err, InvalidInputError)
        self.assertIn("目标数据库不存在", str(err))

    def test_unreachable_and_lost_connection(self):
        for errno in (2002, 2003, 2005, 2013):
            with self.subTest(errno=errno):
                self.assertIsInstance(self._translate(self._Fake(errno)), UpstreamUnavailableError)

    def test_timeout_text_wins(self):
        self.assertIsInstance(self._translate(self._Fake(None, "Can't connect (timed out)")), UpstreamTimeoutError)

    def test_unknown_error_falls_back_to_502(self):
        err = self._translate(self._Fake(None, "something odd"))
        self.assertIsInstance(err, ServiceUnavailableError)
        self.assertIn("数据库操作失败", str(err))

    def test_timeout_guard_returns_504(self):
        client = TestClient(app, raise_server_exceptions=False)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        origin = service.CONNECTIONS_FILE
        service.CONNECTIONS_FILE = Path(tmp.name) / "connections.json"
        self.addCleanup(lambda: setattr(service, "CONNECTIONS_FILE", origin))

        import time

        def slow_verify(**kwargs):
            time.sleep(0.2)

        with patch.object(mysql_client, "verify_database", side_effect=slow_verify), \
                patch.object(mysql_client, "MYSQL_OPERATION_TIMEOUT_S", 0.01):
            r = client.post("/api/database-connections", json=BASE)
        self.assertEqual(r.status_code, 504)
        self.assertIn("超时", r.json()["message"])


class DegradeCase(ApiCase):
    def test_corrupt_manifest_degrades_to_empty(self):
        Path(service.CONNECTIONS_FILE).write_text("{not json", encoding="utf-8")
        self.assertEqual(self.client.get("/api/database-connections").json(), [])

    def test_non_array_manifest_degrades_to_empty(self):
        Path(service.CONNECTIONS_FILE).write_text(json.dumps({"a": 1}), encoding="utf-8")
        self.assertEqual(self.client.get("/api/database-connections").json(), [])

    def test_damaged_entry_is_skipped(self):
        good = {**BASE, "created_at": "2026-12-05T00:00:00+00:00", "updated_at": "2026-12-05T00:00:00+00:00"}
        Path(service.CONNECTIONS_FILE).write_text(json.dumps([good, {"name": "坏记录"}]), encoding="utf-8")
        rows = self.client.get("/api/database-connections").json()
        self.assertEqual([row["name"] for row in rows], ["生产库"])
        self.assertNotIn("password", rows[0])

    def test_no_endpoint_returns_password(self):
        with patch.object(mysql_client, "verify_database"):
            self._create()
        for path in (
            "/api/database-connections",
            "/api/database-connections/%E7%94%9F%E4%BA%A7%E5%BA%93/tables",
        ):
            with self.subTest(path=path), patch.object(mysql_client, "list_tables", return_value=[]):
                self.assertNotIn("password", self.client.get(path).text)


class ProbeColumnsCase(unittest.TestCase):
    """零行探测：只读 ``description`` 不取数，游标必须缓冲（否则关闭时报 Unread result found）。"""

    class _Cursor:
        def __init__(self):
            self.description = (("total", 246, None, None, None, None, None),)
            self.buffered = None
            self.closed = False
            self.statements = []

        def execute(self, statement, params=()):
            self.statements.append((statement, params))

        def close(self):
            self.closed = True

    class _Conn:
        def __init__(self, cursor):
            self._cursor = cursor
            self.closed = False

        def cursor(self, buffered=False):
            self._cursor.buffered = buffered
            return self._cursor

        def close(self):
            self.closed = True

    def test_wraps_statement_buffers_cursor_and_maps_columns(self):
        cursor = self._Cursor()
        conn = self._Conn(cursor)
        with patch.object(mysql_client, "_connect", return_value=conn):
            columns = mysql_client.probe_columns(
                host="h", port=3306, username="u", password="p", database="d",
                statement="SELECT SUM(x) AS total FROM t", params=("v",))
        self.assertEqual(columns, [{"name": "total", "type_code": 246}])
        self.assertEqual(cursor.statements[0][0],
                         "SELECT * FROM (SELECT SUM(x) AS total FROM t) AS _probe LIMIT 0")
        self.assertEqual(cursor.statements[0][1], ("v",))
        self.assertTrue(cursor.buffered)
        self.assertTrue(cursor.closed)
        self.assertTrue(conn.closed)


if __name__ == "__main__":
    unittest.main()
