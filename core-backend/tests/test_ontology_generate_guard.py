"""生成结果语义校验闸（``services/ontology_generate_guard.py``）单测。

覆盖：合法分片放行；提示词的每类硬约束被违反时抛 400 并给出可定位文案；
模板本身必须通过该闸（模板与提示词口径同源，模板违规等于教模型违规）。

运行：
    cd core-backend && python -m pytest tests/test_ontology_generate_guard.py -q
"""

import copy
import sys
import unittest
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from errors import InvalidInputError  # noqa: E402
from schemas import BehaviorItem, OntologyData  # noqa: E402
from services.ontology_generate_guard import validate_generated_ontology  # noqa: E402
from services.validators import validate_op_type  # noqa: E402

TEMPLATE_PATH = Path(__file__).resolve().parent.parent.parent / ".data" / "templates" / "onto_template.yaml"


def base_doc() -> dict:
    """最小合法分片：概念（含 status）+ 创建类行为 + 计算函数。"""
    return {
        "metadata": {},
        "concepts": [
            {
                "name": "Order",
                "title": "订单",
                "attributes": [
                    {"name": "orderId", "type": "string", "title": "订单编号"},
                    {
                        "name": "status",
                        "type": "string",
                        "title": "状态",
                        "constraint": {"enum": ["待入库", "已入库"], "required": True},
                    },
                ],
            }
        ],
        "behaviors": [
            {
                "name": "CreateOrder",
                "title": "创建订单",
                "op_type": "command",
                "related_concept": "Order",
                "params": {"orderId": {"type": "string", "title": "订单编号", "required": True}},
                "response": {
                    "result": {
                        "type": "array",
                        "title": "新建的订单",
                        "items": {"type": "object", "properties": {"orderId": {"type": "string", "title": "编号"}}},
                    }
                },
                "from_status": "",
                "to_status": "待入库",
            }
        ],
        "functions": [
            {
                "name": "calcQty",
                "title": "数量计算",
                "related_concepts": ["Order"],
                "params": {},
                "response": {"qty": {"type": "number", "title": "数量"}},
                "code_file": "functions/calcQty.py",
                "type": "CALCULATION",
            }
        ],
    }


class TestGenerateGuard(unittest.TestCase):
    def assert_rejected(self, doc: dict, keyword: str) -> None:
        with self.assertRaises(InvalidInputError) as ctx:
            validate_generated_ontology(OntologyData(**doc))
        self.assertIn(keyword, str(ctx.exception))

    def test_合法分片放行(self) -> None:
        validate_generated_ontology(OntologyData(**base_doc()))

    def test_模板本身通过闸(self) -> None:
        """模板是提示词的骨架，必须与校验口径同源（模板违规 = 教模型违规）。"""
        validate_generated_ontology(OntologyData(**yaml.safe_load(TEMPLATE_PATH.read_text(encoding="utf-8"))))

    def test_前缀与返回结构冲突被拒(self) -> None:
        doc = base_doc()
        doc["behaviors"][0]["response"] = {"affected_rows": {"type": "integer", "title": "影响行数"}}
        self.assert_rejected(doc, "应返回 result")

    def test_op_type非法但带写操作特征被拒(self) -> None:
        doc = base_doc()
        doc["behaviors"][0]["op_type"] = "update"  # Pydantic 归一为空串
        self.assert_rejected(doc, "未声明合法的操作类型")

    def test_op_type大小写手误归一为合法值(self) -> None:
        """``Command`` / ``QUERY`` 属手误，按合法值收敛（不得静默退化为 query）。"""
        doc = base_doc()
        doc["behaviors"][0]["op_type"] = "Command"
        validate_generated_ontology(OntologyData(**doc))

    def test_关联概念不存在被拒(self) -> None:
        doc = base_doc()
        doc["behaviors"][0]["related_concept"] = "MissingConcept"
        self.assert_rejected(doc, "关联概念不存在")

    def test_对象关系缺连接属性被拒(self) -> None:
        doc = base_doc()
        doc["object_relations"] = [
            {"name": "HasOrder", "title": "拥有订单", "source": "Order", "target": "Order",
             "cardinality": "1..* : 1..1", "relation_type": ["Functional"]}
        ]
        self.assert_rejected(doc, "必须同时填写 source_attr / target_attr")

    def test_基数与关系类型不自洽被拒(self) -> None:
        doc = base_doc()
        doc["concepts"].append(copy.deepcopy(doc["concepts"][0]))
        doc["concepts"][1]["name"] = "OrderLine"
        doc["concepts"][1]["attributes"] = [
            {"name": "lineId", "type": "string", "title": "明细编号"},
            {"name": "status", "type": "string", "title": "状态",
             "constraint": {"enum": ["待入库"], "required": True}},
        ]
        doc["object_relations"] = [
            {"name": "HasLine", "title": "包含明细", "source": "Order", "target": "OrderLine",
             "cardinality": "1..* : 1..1", "source_attr": "orderId", "target_attr": "lineId"}
        ]
        self.assert_rejected(doc, "与 relation_type 不自洽")

    def test_基数的函数性推导(self) -> None:
        """函数性按基数上界推导：max=1 才有对应唯一性，min 下界不影响。"""
        base = base_doc()
        base["concepts"].append(copy.deepcopy(base["concepts"][0]))
        base["concepts"][1]["name"] = "OrderLine"
        base["concepts"][1]["attributes"] = [
            {"name": "lineId", "type": "string", "title": "明细编号"},
            {"name": "status", "type": "string", "title": "状态",
             "constraint": {"enum": ["待入库"], "required": True}},
        ]
        for cardinality, relation_type in (
            ("1..1 : 1..1", ["Functional", "InverseFunctional"]),
            ("0..1 : 1..1", ["Functional", "InverseFunctional"]),
            ("1..1 : 0..1", ["Functional", "InverseFunctional"]),
            ("0..1 : 0..1", ["Functional", "InverseFunctional"]),
            ("1..1 : 1..*", ["InverseFunctional"]),
            ("0..1 : 1..*", ["InverseFunctional"]),
            ("1..1 : 0..*", ["InverseFunctional"]),
            ("1..* : 1..1", ["Functional"]),
            ("1..* : 0..1", ["Functional"]),
            ("2..5 : 1..1", ["Functional"]),
            ("1..* : 1..*", []),
            ("0..* : 0..*", []),
            ("2..5 : 0..*", []),
        ):
            doc = copy.deepcopy(base)
            doc["object_relations"] = [
                {"name": "HasLine", "title": "包含明细", "source": "Order", "target": "OrderLine",
                 "cardinality": cardinality, "relation_type": relation_type,
                 "source_attr": "orderId", "target_attr": "lineId"}
            ]
            validate_generated_ontology(OntologyData(**doc))

        doc = copy.deepcopy(base)
        doc["object_relations"] = [
            {"name": "HasLine", "title": "包含明细", "source": "Order", "target": "OrderLine",
             "cardinality": "0..1 : 1..*", "relation_type": ["Functional"],
             "source_attr": "orderId", "target_attr": "lineId"}
        ]
        self.assert_rejected(doc, "与 relation_type 不自洽")

    def test_函数code_file不符被拒(self) -> None:
        doc = base_doc()
        doc["functions"][0]["code_file"] = "calcQty.py"
        self.assert_rejected(doc, "code_file 必须为")

    def test_函数返回缺title被拒(self) -> None:
        doc = base_doc()
        doc["functions"][0]["response"]["qty"].pop("title")
        self.assert_rejected(doc, "qty 缺少 title")

    def test_规则未关联函数被拒(self) -> None:
        doc = base_doc()
        doc["rules"] = [
            {"name": "QtyValid", "title": "数量校验", "behavior": "CreateOrder",
             "related_functions": [], "position": "前置"}
        ]
        self.assert_rejected(doc, "必须至少关联一个函数")

    def test_规则后置介入被拒(self) -> None:
        doc = base_doc()
        doc["rules"] = [
            {"name": "QtyValid", "title": "数量校验", "behavior": "CreateOrder",
             "related_functions": ["calcQty"], "position": "后置"}
        ]
        self.assert_rejected(doc, "position 只能填「前置」")

    def test_子概念重复父属性被拒(self) -> None:
        doc = base_doc()
        child = {
            "name": "UrgentOrder",
            "title": "加急订单",
            "sub_class_of": "Order",
            "attributes": [{"name": "orderId", "type": "string", "title": "订单编号"}],
        }
        doc["concepts"].append(child)
        self.assert_rejected(doc, "重复声明了父概念")

    def test_实例标签指向不存在属性被拒(self) -> None:
        doc = base_doc()
        doc["concepts"][0]["instance_label"] = "missingAttr"
        self.assert_rejected(doc, "不是该概念已定义的属性")

    def test_多问题一次性回报(self) -> None:
        doc = base_doc()
        doc["functions"][0]["code_file"] = "x.py"
        doc["behaviors"][0]["related_concept"] = "MissingConcept"
        with self.assertRaises(InvalidInputError) as ctx:
            validate_generated_ontology(OntologyData(**doc))
        message = str(ctx.exception)
        self.assertIn("code_file", message)
        self.assertIn("关联概念不存在", message)

    def test_query行为全选填参数放行(self) -> None:
        """全量清单查询允许参数全部选填（需求文档已确认的例外口径）。"""
        doc = {
            "concepts": copy.deepcopy(base_doc()["concepts"]),
            "behaviors": [{
                "name": "QueryOrder", "title": "查询订单", "op_type": "query",
                "related_concept": "Order",
                "params": {"orderId": {"type": "string", "title": "订单编号", "required": False}},
                "response": {
                    "result": {
                        "type": "array", "title": "订单列表",
                        "items": {"type": "object", "properties": {
                            "orderId": {"type": "string", "title": "订单编号"}
                        }},
                    }
                },
            }],
        }
        validate_generated_ontology(OntologyData(**doc))

    def test_query行为参数仍须来自概念属性(self) -> None:
        """query 与 command 同一口径：params 必须取自关联概念的属性英文名。"""
        doc = {
            "concepts": copy.deepcopy(base_doc()["concepts"]),
            "behaviors": [{
                "name": "QueryOrder", "title": "查询订单", "op_type": "query",
                "related_concept": "Order",
                "params": {
                    "orderId": {"type": "string", "title": "订单编号", "required": False},
                    "occurredAtFrom": {"type": "string", "title": "发生时间起", "required": False},
                },
                "response": {
                    "result": {
                        "type": "array", "title": "订单列表",
                        "items": {"type": "object", "properties": {
                            "orderId": {"type": "string", "title": "订单编号"}
                        }},
                    }
                },
            }],
        }
        with self.assertRaises(InvalidInputError) as ctx:
            validate_generated_ontology(OntologyData(**doc))
        self.assertIn("不是概念 Order 的属性", str(ctx.exception))

    def test_command行为参数仍须来自概念属性(self) -> None:
        doc = base_doc()
        doc["behaviors"][0]["params"]["notAnAttr"] = {
            "type": "string", "title": "非法参数", "required": False,
        }
        self.assert_rejected(doc, "不是概念 Order 的属性")

    # ─── 跨分片引用（同版本已生成分片作为引用上下文） ────────────────────────────

    def test_对象关系分片可引用兄弟分片的概念与属性(self) -> None:
        peer = OntologyData(**{
            "concepts": [
                {"name": "Order", "title": "订单", "attributes": [
                    {"name": "orderId", "type": "string", "title": "订单编号"}]},
                {"name": "OrderLine", "title": "订单行", "attributes": [
                    {"name": "lineId", "type": "string", "title": "行编号"},
                    {"name": "orderId", "type": "string", "title": "订单编号"}]},
            ]
        })
        shard = OntologyData(**{"object_relations": [
            {"name": "HasLine", "title": "包含订单行", "source": "Order", "target": "OrderLine",
             "cardinality": "1..1 : 1..*", "relation_type": ["InverseFunctional"],
             "source_attr": "orderId", "target_attr": "orderId"}
        ]})
        validate_generated_ontology(shard, [peer])

    def test_对象关系引用不存在的概念仍被拒(self) -> None:
        peer = OntologyData(**{"concepts": [
            {"name": "Order", "title": "订单", "attributes": [
                {"name": "orderId", "type": "string", "title": "订单编号"}]}
        ]})
        shard = OntologyData(**{"object_relations": [
            {"name": "HasLine", "title": "包含订单行", "source": "Order", "target": "Ghost",
             "cardinality": "1..1 : 1..*", "relation_type": ["InverseFunctional"],
             "source_attr": "orderId", "target_attr": "orderId"}
        ]})
        with self.assertRaises(InvalidInputError) as ctx:
            validate_generated_ontology(shard, [peer])
        self.assertIn("目标概念不存在", str(ctx.exception))

    def test_行为分片可引用兄弟分片的概念(self) -> None:
        peer = OntologyData(**base_doc())
        peer.behaviors = []
        shard = OntologyData(**{"behaviors": copy.deepcopy(base_doc()["behaviors"])})
        validate_generated_ontology(shard, [peer])

    def test_函数分片可引用兄弟分片的概念(self) -> None:
        peer = OntologyData(**base_doc())
        peer.behaviors = []
        shard = OntologyData(**{"functions": copy.deepcopy(base_doc()["functions"])})
        validate_generated_ontology(shard, [peer])

    def test_规则分片可引用兄弟分片的行为与函数(self) -> None:
        peer = OntologyData(**{
            "behaviors": [{
                "name": "QueryOrder", "title": "查询订单", "op_type": "query",
                "related_concept": "Order", "params": {},
            }],
            "functions": copy.deepcopy(base_doc()["functions"]),
        })
        shard = OntologyData(**{"rules": [
            {"name": "QtyValid", "title": "数量校验", "behavior": "QueryOrder",
             "related_functions": ["calcQty"], "position": "前置",
             "data_supplements": ["QueryOrder"]}
        ]})
        validate_generated_ontology(shard, [peer])


class TestOpTypeSemantics(unittest.TestCase):
    """``validate_op_type``：值域归一后仍可判定读写语义反转的场景（保存期同口径）。"""

    def test_大小写手误按合法值收敛(self) -> None:
        self.assertEqual(BehaviorItem(name="CreateOrder", op_type="CMD").op_type, "")

    def test_空op_type且带状态跃迁被拒(self) -> None:
        behavior = BehaviorItem(
            name="CancelOrder", op_type="cancel", from_status="待入库", to_status="已取消"
        )
        with self.assertRaises(InvalidInputError) as ctx:
            validate_op_type(behavior)
        self.assertIn("未声明合法的操作类型", str(ctx.exception))

    def test_空op_type且返回影响行数被拒(self) -> None:
        behavior = BehaviorItem(
            name="RemoveOrder",
            op_type="",
            response={"affected_rows": {"type": "integer", "title": "影响行数"}},
        )
        with self.assertRaises(InvalidInputError):
            validate_op_type(behavior)

    def test_纯查询意图的空op_type放行(self) -> None:
        """无状态跃迁、无影响行数返回 → 运行期按 query 处理，不拦（存量兼容）。"""
        validate_op_type(BehaviorItem(name="QueryOrder", op_type=""))


if __name__ == "__main__":
    unittest.main()
