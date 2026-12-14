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

    def test_trailing_semicolon_normalized(self):
        """末尾分号要裁掉：执行侧会包成 ``SELECT * FROM (<statement>) AS _q``，内层分号即 1064。"""
        result = self.validate("SELECT a FROM purchase_record LIMIT 10;")
        self.assertEqual(result["statement"], "SELECT a FROM purchase_record LIMIT 10")

    def test_trailing_semicolons_and_whitespace_normalized(self):
        result = self.validate("  SELECT a FROM purchase_record LIMIT 10 ;;  \n")
        self.assertEqual(result["statement"], "SELECT a FROM purchase_record LIMIT 10")

    def test_semicolon_inside_string_literal_kept(self):
        """只裁末尾：字符串常量里的分号原样保留（末尾是引号，不会被误裁）。"""
        statement = "SELECT * FROM purchase_record WHERE unit = 'kg;'"
        self.assertEqual(sql_guard.normalize(statement), statement)
        self.assertEqual(sql_guard.normalize(statement + ";"), statement)

    def test_inner_semicolon_still_rejected(self):
        """裁末尾不放松安全边界：中间的语句分隔符仍是多语句。"""
        with self.assertRaises(InvalidInputError) as ctx:
            self.validate("SELECT a FROM purchase_record; DROP TABLE purchase_record;")
        self.assertIn("单条", str(ctx.exception.detail))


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

    def test_bind_skips_line_comment(self):
        """注释里的 ``:x`` 不是参数：校验阶段（_mask_params）就跳过，绑定阶段必须同口径。"""
        sql, params = sql_guard.bind(
            "SELECT a FROM t WHERE a = :a -- 备注：这里写 :x\n", {"a": 1})
        self.assertEqual(sql, "SELECT a FROM t WHERE a = %s -- 备注：这里写 :x\n")
        self.assertEqual(params, (1,))

    def test_bind_skips_block_comment(self):
        sql, params = sql_guard.bind("SELECT /* :x */ a FROM t WHERE a = :a", {"a": 2})
        self.assertEqual(sql, "SELECT /* :x */ a FROM t WHERE a = %s")
        self.assertEqual(params, (2,))

    def test_validate_and_bind_agree_on_commented_placeholder(self):
        """回归（2026-12-10）：曾出现「校验通过 → 探测 400 缺少参数值」的自相矛盾。"""
        checked = sql_guard.validate("SELECT a FROM t WHERE a = :a -- 备注 :x", ["t"])
        sql, params = sql_guard.bind(checked["statement"], {"a": 1})
        self.assertEqual(checked["params"], ["a"])
        self.assertEqual(sql.count("%s"), 1)
        self.assertEqual(params, (1,))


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


class ScriptStepCase(unittest.TestCase):
    """事务步骤校验 ``validate_script_step``：按 ``op`` 放行 DML，其余口径与只读守卫一致。

    与 ``validate`` 的差别只有「允许 INSERT/UPDATE/DELETE」；单语句、表白名单、``:name`` 参数、
    禁 DDL/REPLACE/危险函数这些边界必须同口径，否则事务接口会成为绕过守卫的旁路。
    """

    def check(self, statement: str, op: str = "update", tables=None) -> dict:
        return sql_guard.validate_script_step(statement, op, TABLES if tables is None else tables)

    def assert_rejected(self, statement: str, op: str = "update", tables=None, keyword: str = ""):
        with self.assertRaises(InvalidInputError) as ctx:
            self.check(statement, op, tables)
        if keyword:
            self.assertIn(keyword, str(ctx.exception.detail))
        return str(ctx.exception.detail)

    # ─── 四类 op 的正常路径 ────────────────────────────────────────────────

    def test_four_ops_accepted(self):
        cases = (
            ("insert", "INSERT INTO purchase_record (purchaseOrderId) VALUES (:orderId)", ["orderId"]),
            ("update", "UPDATE purchase_record SET arrivalQuantity = :qty "
                       "WHERE purchaseOrderId = :orderId", ["qty", "orderId"]),
            ("delete", "DELETE FROM purchase_record WHERE purchaseOrderId = :orderId", ["orderId"]),
            ("query", "SELECT purchaseOrderId FROM purchase_record "
                      "WHERE purchaseOrderId = :orderId", ["orderId"]),
        )
        for op, statement, params in cases:
            with self.subTest(op=op):
                checked = self.check(statement, op)
                self.assertTrue(checked["ok"])
                self.assertEqual(checked["tables"], ["purchase_record"])
                self.assertEqual(checked["params"], params)

    def test_write_statement_has_no_limit_warning(self):
        """LIMIT 提示只对守卫查询有意义：写步骤本来就不该带 LIMIT。"""
        self.assertEqual(self.check(
            "UPDATE purchase_record SET arrivalQuantity = 1 WHERE purchaseOrderId = :id", "update")["warnings"], [])

    def test_query_without_limit_warns(self):
        checked = self.check("SELECT purchaseOrderId FROM purchase_record", "query")
        self.assertTrue(any("LIMIT" in item for item in checked["warnings"]))

    def test_trailing_semicolon_normalized(self):
        checked = self.check("DELETE FROM purchase_record WHERE purchaseOrderId = :id;", "delete")
        self.assertEqual(checked["statement"], "DELETE FROM purchase_record WHERE purchaseOrderId = :id")

    # ─── 拒绝路径 ─────────────────────────────────────────────────────────

    def test_ddl_rejected(self):
        for statement in ("DROP TABLE purchase_record", "ALTER TABLE purchase_record ADD c int",
                          "CREATE TABLE x (a int)", "TRUNCATE TABLE purchase_record"):
            with self.subTest(statement=statement):
                self.assert_rejected(statement, "delete")

    def test_replace_rejected(self):
        """REPLACE INTO 在 sqlglot 里被解析成 Insert，必须按首关键字单独拦一道。"""
        self.assert_rejected("REPLACE INTO purchase_record (a) VALUES (1)", "insert", keyword="REPLACE")

    def test_multiple_statements_rejected(self):
        self.assert_rejected("DELETE FROM purchase_record; DROP TABLE purchase_record", "delete", keyword="单条")

    def test_op_mismatch_rejected(self):
        """语句类型必须与声明的 op 一致：UPDATE 冒充 insert 会绕开执行侧的期望行数语义。"""
        self.assert_rejected("UPDATE purchase_record SET a = 1", "insert", keyword="不一致")
        self.assert_rejected("SELECT a FROM purchase_record", "delete", keyword="不一致")

    def test_table_outside_whitelist_rejected(self):
        self.assert_rejected("DELETE FROM secret_table WHERE id = :id", "delete",
                             keyword="不在本次选中的表内")

    def test_subquery_table_outside_whitelist_rejected(self):
        self.assert_rejected(
            "UPDATE purchase_record SET a = (SELECT a FROM secret_table LIMIT 1)", "update",
            keyword="secret_table")

    def test_pseudo_param_inside_string_literal_rejected(self):
        self.assert_rejected("UPDATE purchase_record SET a = ':x'", "update", keyword="字符串常量")

    def test_forbidden_function_rejected(self):
        self.assert_rejected("DELETE FROM purchase_record WHERE SLEEP(1)", "delete", keyword="SLEEP")

    def test_too_long_statement_rejected(self):
        self.assert_rejected("UPDATE purchase_record SET a = " + "1" * sql_guard.MAX_SQL_LEN,
                             "update", keyword="超过")

    def test_empty_statement_rejected(self):
        self.assert_rejected("   ", "update", keyword="请填写")

    def test_empty_whitelist_rejected(self):
        self.assert_rejected("DELETE FROM purchase_record", "delete", tables=[], keyword="至少勾选")

    def test_unknown_op_rejected(self):
        self.assert_rejected("DELETE FROM purchase_record", "truncate", keyword="不支持的操作")


if __name__ == "__main__":
    unittest.main()
