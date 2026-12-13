"""行为返回结构（``response``）契约的单元 + 端点测试。

口径来源：``prompts/ontology_generate.py`` 的 behaviors 段（生成提示词）与
``.data/templates/onto_template.yaml`` 的样例——配置层只描述统一信封里的 ``data``：

* 顶层键二选一：``result``（query / 创建类 command）与 ``affected_rows``（状态变更 / 删除类）；
* 禁止 ``code`` / ``data`` / ``success`` / ``error`` 包装层；
* ``result`` = array + items(object)，``affected_rows`` = integer。

单条命令复现：
    cd core-backend && python -m unittest tests.test_behavior_response -v
"""

import sys
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient  # noqa: E402

from errors import InvalidInputError  # noqa: E402
from main import app  # noqa: E402
from schemas import BehaviorItem, ConceptItem, OntologyData  # noqa: E402
from services.behavior_response import validate_behavior_response  # noqa: E402

RESULT_SPEC = {"type": "array", "items": {"type": "object", "properties": {"orderId": {"type": "string"}}}}
AFFECTED_SPEC = {"type": "integer", "title": "影响行数", "example": 1}


def behavior(name: str, op_type: str = "command", response=None) -> BehaviorItem:
    return BehaviorItem(name=name, op_type=op_type, response=response or {})


class TestValidator(unittest.TestCase):
    """业务层校验：合法形态放行，越界形态 400。"""

    def test_空返回结构放行_存量兼容(self) -> None:
        # 订单排程 / 货品BOM及工艺 整批行为未声明 response，硬拦会锁死这些本体
        validate_behavior_response(behavior("CreateOrder"))
        validate_behavior_response(behavior("QueryOrder", op_type="query"))

    def test_创建类返回result放行(self) -> None:
        validate_behavior_response(behavior("CreateOrder", response={"result": RESULT_SPEC}))

    def test_状态变更类返回affected_rows放行(self) -> None:
        validate_behavior_response(behavior("CancelOrder", response={"affected_rows": AFFECTED_SPEC}))

    def test_查询类返回result放行(self) -> None:
        validate_behavior_response(behavior("QueryOrderSQL", op_type="query", response={"result": RESULT_SPEC}))

    def test_无明确语义前缀的行为两种形态都放行(self) -> None:
        # Receive / Deploy 之类不参与命名推断，避免误判「收货入库」为创建类
        validate_behavior_response(behavior("ReceiveRawMaterial", response={"affected_rows": AFFECTED_SPEC}))
        validate_behavior_response(behavior("ReceiveRawMaterial", response={"result": RESULT_SPEC}))

    def test_包装层拒绝(self) -> None:
        for wrapper in ("code", "data", "success", "error", "status_code"):
            with self.subTest(wrapper=wrapper):
                with self.assertRaises(InvalidInputError) as ctx:
                    validate_behavior_response(behavior("QueryOrder", op_type="query", response={wrapper: {}}))
                self.assertIn("包装层", str(ctx.exception))

    def test_未知顶层键拒绝(self) -> None:
        with self.assertRaises(InvalidInputError) as ctx:
            validate_behavior_response(behavior("QueryOrder", op_type="query", response={"rows": RESULT_SPEC}))
        self.assertIn("只允许 result 或 affected_rows", str(ctx.exception))

    def test_result与affected_rows混用拒绝(self) -> None:
        with self.assertRaises(InvalidInputError) as ctx:
            validate_behavior_response(
                behavior("CreateOrder", response={"result": RESULT_SPEC, "affected_rows": AFFECTED_SPEC})
            )
        self.assertIn("不得混用", str(ctx.exception))

    def test_查询类不得返回affected_rows(self) -> None:
        with self.assertRaises(InvalidInputError) as ctx:
            validate_behavior_response(
                behavior("QueryOrder", op_type="query", response={"affected_rows": AFFECTED_SPEC})
            )
        self.assertIn("不能返回 affected_rows", str(ctx.exception))

    def test_result必须是数组(self) -> None:
        with self.assertRaises(InvalidInputError) as ctx:
            validate_behavior_response(
                behavior("CreateOrder", response={"result": {"type": "object", "properties": {}}})
            )
        self.assertIn("必须是数组", str(ctx.exception))

    def test_result缺少items拒绝(self) -> None:
        with self.assertRaises(InvalidInputError) as ctx:
            validate_behavior_response(behavior("CreateOrder", response={"result": {"type": "array"}}))
        self.assertIn("缺少 items", str(ctx.exception))

    def test_result_items必须为对象(self) -> None:
        with self.assertRaises(InvalidInputError) as ctx:
            validate_behavior_response(
                behavior("CreateOrder", response={"result": {"type": "array", "items": {"type": "string"}}})
            )
        self.assertIn("items 必须是对象", str(ctx.exception))

    def test_result不是对象拒绝(self) -> None:
        with self.assertRaises(InvalidInputError):
            validate_behavior_response(behavior("CreateOrder", response={"result": "array"}))

    def test_affected_rows必须是整数(self) -> None:
        for type_name in ("number", "string", ""):
            with self.subTest(type_name=type_name):
                with self.assertRaises(InvalidInputError) as ctx:
                    validate_behavior_response(
                        behavior("CancelOrder", response={"affected_rows": {"type": type_name}})
                    )
                self.assertIn("必须是整数", str(ctx.exception))

    def test_affected_rows不是对象拒绝(self) -> None:
        with self.assertRaises(InvalidInputError):
            validate_behavior_response(behavior("CancelOrder", response={"affected_rows": "integer"}))

    def test_创建类前缀不得用affected_rows(self) -> None:
        for name in ("CreateOrder", "AddSchedTask", "ImportSupplier", "InsertRow", "NewBatch"):
            with self.subTest(name=name):
                with self.assertRaises(InvalidInputError) as ctx:
                    validate_behavior_response(behavior(name, response={"affected_rows": AFFECTED_SPEC}))
                self.assertIn("应返回 result", str(ctx.exception))

    def test_变更删除类前缀不得回显result(self) -> None:
        for name in ("UpdateOrder", "DeleteOrder", "RemoveRow", "CancelPurchaseRecord"):
            with self.subTest(name=name):
                with self.assertRaises(InvalidInputError) as ctx:
                    validate_behavior_response(behavior(name, response={"result": RESULT_SPEC}))
                self.assertIn("应返回 affected_rows", str(ctx.exception))


class TestEndpoint(unittest.TestCase):
    """端点覆盖：POST / PUT 命中校验 → 400 统一错误体；合法形态照常落盘（201 / 200）。"""

    def setUp(self) -> None:
        self.data = OntologyData(
            concepts=[ConceptItem(
                name="PurchaseRecord",
                attributes=[{"name": "status", "type": "string",
                             "constraint": {"enum": ["待入库", "已取消"], "required": True}}],
            )],
            behaviors=[BehaviorItem(name="CancelPurchaseRecord", op_type="command",
                                    related_concept="PurchaseRecord", response={"affected_rows": AFFECTED_SPEC})],
        )
        self.client = TestClient(app)
        for target, value in (
            ("get_ontology_names", AsyncMock(return_value=("SC", "ON"))),
            ("load_ontology_data", MagicMock(return_value=self.data)),
            ("save_ontology_data", MagicMock()),
        ):
            patcher = patch(f"routers.behaviors.{target}", value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_新建行为_合法返回结构_201(self) -> None:
        body = {"name": "CreatePurchaseRecord", "op_type": "command",
                "related_concept": "PurchaseRecord", "response": {"result": RESULT_SPEC}}
        resp = self.client.post("/api/ontologies/1/behaviors", json=body)
        self.assertEqual(resp.status_code, 201, resp.text)

    def test_新建行为_包装层_400(self) -> None:
        body = {"name": "QueryRecord", "op_type": "query",
                "response": {"code": {"type": "integer"}, "data": {"type": "array"}}}
        resp = self.client.post("/api/ontologies/1/behaviors", json=body)
        self.assertEqual(resp.status_code, 400, resp.text)
        self.assertEqual(resp.json()["code"], 400)
        self.assertIn("包装层", resp.json()["message"])

    def test_更新行为_语义不符_400(self) -> None:
        body = {"name": "CancelPurchaseRecord", "op_type": "command",
                "related_concept": "PurchaseRecord", "response": {"result": RESULT_SPEC}}
        resp = self.client.put("/api/ontologies/1/behaviors/CancelPurchaseRecord", json=body)
        self.assertEqual(resp.status_code, 400, resp.text)
        self.assertIn("应返回 affected_rows", resp.json()["message"])

    def test_更新行为_合法返回结构_200(self) -> None:
        body = {"name": "CancelPurchaseRecord", "op_type": "command",
                "related_concept": "PurchaseRecord", "response": {"affected_rows": AFFECTED_SPEC}}
        resp = self.client.put("/api/ontologies/1/behaviors/CancelPurchaseRecord", json=body)
        self.assertEqual(resp.status_code, 200, resp.text)


if __name__ == "__main__":
    unittest.main()
