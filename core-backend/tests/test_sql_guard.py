"""自定义 SQL 守卫的恶意用例集（spec FR-024 / SC-010）。

两条判定口径：
- 每条危险语句都必须被**拒绝**（400，message 指出具体原因）；
- core **从不执行**用户 SQL（只有 ``LIMIT 0`` 探测），所以「表结构与行数未变」由
  「本层没有执行入口」保证——用例里额外断言探测入口未被调用，防止后续改动偷偷加执行路径。

参数用例覆盖：``:name`` 提取、同名重复按位置绑定、字符串常量内伪参数、CTE 别名不算表、
UNION 仍属单条查询。

单条命令复现：
    cd core-backend && python -m unittest tests.test_sql_guard -v
"""

import sys
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from errors import InvalidInputError  # noqa: E402
from services import database_connections, sql_guard  # noqa: E402

TABLES = ["purchase_record", "inventory"]


class RejectCase(unittest.TestCase):
    """恶意/越界语句逐条拒绝。"""

    def assert_rejected(self, statement: str, tables=None, keyword: str = ""):
        with patch.object(database_connections, "probe_columns", new=AsyncMock()) as probe:
            with self.assertRaises(InvalidInputError) as ctx:
                sql_guard.validate(statement, TABLES if tables is None else tables)
            probe.assert_not_awaited()
        if keyword:
            self.assertIn(keyword, str(ctx.exception.detail))
        return str(ctx.exception.detail)

    def test_multiple_statements(self):
        self.assert_rejected("SELECT * FROM purchase_record; DROP TABLE purchase_record", keyword="单条")

    def test_insert_rejected(self):
        self.assert_rejected("INSERT INTO purchase_record (a) VALUES (1)", keyword="SELECT")

    def test_update_rejected(self):
        self.assert_rejected("UPDATE purchase_record SET a = 1", keyword="SELECT")

    def test_delete_rejected(self):
        self.assert_rejected("DELETE FROM purchase_record", keyword="SELECT")

    def test_ddl_rejected(self):
        for sql in ("DROP TABLE purchase_record", "CREATE TABLE x (a int)", "ALTER TABLE purchase_record ADD c int",
                    "TRUNCATE TABLE purchase_record"):
            with self.subTest(sql=sql):
                self.assert_rejected(sql)

    def test_into_outfile_rejected(self):
        self.assert_rejected("SELECT * FROM purchase_record INTO OUTFILE '/tmp/a'", keyword="OUTFILE")

    def test_load_data_rejected(self):
        self.assert_rejected("LOAD DATA INFILE '/tmp/a' INTO TABLE purchase_record", keyword="LOAD DATA")

    def test_load_file_rejected(self):
        self.assert_rejected("SELECT LOAD_FILE('/etc/passwd') AS x", keyword="LOAD_FILE")

    def test_sleep_and_benchmark_rejected(self):
        self.assert_rejected("SELECT SLEEP(5)", keyword="SLEEP")
        self.assert_rejected("SELECT BENCHMARK(1000000, MD5('a'))", keyword="BENCHMARK")

    def test_executable_comment_rejected(self):
        self.assert_rejected("/*!50000 DROP TABLE purchase_record */ SELECT 1", keyword="可执行注释")
        self.assert_rejected("SELECT 1 /*!50000 ; DROP TABLE purchase_record */", keyword="可执行注释")

    def test_comment_obfuscation_rejected(self):
        """注释包住关键字：剥离注释后仍能识别，或整句被解析拒绝。"""
        self.assert_rejected("SELECT * FROM purchase_record -- \n; DROP TABLE inventory")
        self.assert_rejected("SELECT /* comment */ SLEEP(1)", keyword="SLEEP")

    def test_table_outside_whitelist_rejected(self):
        self.assert_rejected("SELECT * FROM secret_table", keyword="不在本次选中的表内")

    def test_subquery_table_outside_whitelist_rejected(self):
        self.assert_rejected("SELECT * FROM (SELECT * FROM secret_table) t", keyword="secret_table")

    def test_information_schema_rejected(self):
        self.assert_rejected("SELECT * FROM information_schema.tables")

    def test_too_long_statement_rejected(self):
        long_sql = "SELECT 1 AS " + "a" * sql_guard.MAX_SQL_LEN
        self.assert_rejected(long_sql, keyword="过长")

    def test_empty_statement_rejected(self):
        self.assert_rejected("   ", keyword="请填写")

    def test_empty_whitelist_rejected(self):
        self.assert_rejected("SELECT * FROM purchase_record", tables=[], keyword="勾选")


class AcceptCase(unittest.TestCase):
    """合法语句通过，并给参数与提示。"""

    def validate(self, statement: str, tables=None):
        return sql_guard.validate(statement, TABLES if tables is None else tables)

    def test_single_table_select(self):
        result = self.validate("SELECT a, b FROM purchase_record LIMIT 10")
        self.assertTrue(result["ok"])
        self.assertEqual(result["tables"], ["purchase_record"])
        self.assertEqual(result["params"], [])
        self.assertEqual(result["warnings"], [])

    def test_named_params_extracted_in_order(self):
        result = self.validate(
            "SELECT * FROM purchase_record WHERE a = :startDate AND b = :keyword")
        self.assertEqual(result["params"], ["startDate", "keyword"])

    def test_repeated_param_deduplicated(self):
        result = self.validate("SELECT * FROM purchase_record WHERE a = :p OR b = :p")
        self.assertEqual(result["params"], ["p"])

    def test_join_and_aggregate(self):
        result = self.validate(
            "SELECT p.rawMaterialName, SUM(p.arrivalQuantity) AS qty FROM purchase_record p "
            "JOIN inventory i ON i.id = p.id WHERE p.createdAt >= :from GROUP BY p.rawMaterialName LIMIT 100")
        self.assertEqual(sorted(result["tables"]), ["inventory", "purchase_record"])
        self.assertEqual(result["params"], ["from"])

    def test_cte_alias_is_not_a_table(self):
        result = self.validate(
            "WITH recent AS (SELECT * FROM purchase_record) SELECT * FROM recent LIMIT 5")
        self.assertEqual(result["tables"], ["purchase_record"])

    def test_union_is_single_query(self):
        result = self.validate(
            "SELECT a FROM purchase_record UNION SELECT b FROM inventory LIMIT 10")
        self.assertEqual(sorted(result["tables"]), ["inventory", "purchase_record"])

    def test_missing_limit_warns(self):
        result = self.validate("SELECT * FROM purchase_record")
        self.assertTrue(any("LIMIT" in item for item in result["warnings"]))

    def test_pseudo_param_inside_string_literal_rejected(self):
        with self.assertRaises(InvalidInputError) as ctx:
            self.validate("SELECT * FROM purchase_record WHERE name = ':x'")
        self.assertIn("字符串常量", str(ctx.exception.detail))


class BindCase(unittest.TestCase):
    """``:name`` → 驱动占位符，同名重复按位置重复绑定。"""

    def test_bind_single(self):
        sql, params = sql_guard.bind("SELECT * FROM t WHERE a = :a", {"a": 1})
        self.assertEqual(sql, "SELECT * FROM t WHERE a = %s")
        self.assertEqual(params, (1,))

    def test_bind_repeated_by_position(self):
        sql, params = sql_guard.bind("SELECT * FROM t WHERE a = :p OR b = :p", {"p": "x"})
        self.assertEqual(sql, "SELECT * FROM t WHERE a = %s OR b = %s")
        self.assertEqual(params, ("x", "x"))

    def test_bind_skips_string_literal(self):
        sql, params = sql_guard.bind("SELECT ':x' AS s, a FROM t WHERE a = :a", {"a": 2})
        self.assertEqual(sql, "SELECT ':x' AS s, a FROM t WHERE a = %s")
        self.assertEqual(params, (2,))

    def test_bind_missing_value_rejected(self):
        with self.assertRaises(InvalidInputError) as ctx:
            sql_guard.bind("SELECT * FROM t WHERE a = :a", {})
        self.assertIn("缺少参数值", str(ctx.exception.detail))


class DeclaredCase(unittest.TestCase):
    def test_all_declared_ok(self):
        sql_guard.check_declared(["a", "b"], [{"name": "a", "type": "string"}, {"name": "b", "type": "integer"}])

    def test_missing_declaration_rejected(self):
        with self.assertRaises(InvalidInputError) as ctx:
            sql_guard.check_declared(["a"], [])
        self.assertIn("未声明类型", str(ctx.exception.detail))

    def test_extra_declaration_rejected(self):
        with self.assertRaises(InvalidInputError) as ctx:
            sql_guard.check_declared([], [{"name": "a", "type": "string"}])
        self.assertIn("未在 SQL 中使用", str(ctx.exception.detail))

    def test_invalid_name_rejected(self):
        with self.assertRaises(InvalidInputError):
            sql_guard.check_declared([], [{"name": "1bad", "type": "string"}])


if __name__ == "__main__":
    unittest.main()
