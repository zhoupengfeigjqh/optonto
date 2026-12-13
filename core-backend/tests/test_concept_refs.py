"""概念引用改写（services.related_concept_refs）与其在概念路由中的接入契约。

覆盖：改名级联对象关系端点 / 行为关联概念 / 函数关联概念（去重保序）；
删除级联（关系脱钩、行为置空并清空状态跃迁、函数关联概念移除）；
改名后关系三元组撞车的写盘前拦截（ConflictError，且不落盘）。
"""

import asyncio
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from errors import ConflictError  # noqa: E402
from schemas import (  # noqa: E402
    BehaviorItem,
    ConceptItem,
    ConceptRelationItem,
    FunctionItem,
    OntologyData,
    ObjectRelationItem,
)
from services import concept_refs as refs  # noqa: E402


def _data() -> OntologyData:
    return OntologyData(
        concepts=[
            ConceptItem(name="PurchaseOrder", title="采购单"),
            ConceptItem(name="OrderDetail", title="订单行"),
        ],
        object_relations=[
            ObjectRelationItem(name="HasOrderDetail", source="PurchaseOrder", target="OrderDetail"),
            ObjectRelationItem(name="HasOrderDetail", source="OrderDetail", target="PurchaseOrder"),
            ObjectRelationItem(name="HasOther", source="Other", target="Other"),
        ],
        behaviors=[
            BehaviorItem(name="createOrder", related_concept="PurchaseOrder",
                         from_status="草稿", to_status="审批中"),
            BehaviorItem(name="noop", related_concept="OrderDetail"),
        ],
        functions=[
            FunctionItem(name="sumQty", related_concepts=["PurchaseOrder", "OrderDetail", "PurchaseOrder"]),
            FunctionItem(name="otherFn", related_concepts=["OrderDetail"]),
        ],
    )


class TestRenameConceptRefs(unittest.TestCase):
    """改名：三类引用全改写，计数与受影响的条目一致。"""

    def test_改写关系端点_行为概念_函数关联概念(self) -> None:
        data = _data()
        stats = refs.rename_concept_refs(data, "PurchaseOrder", "Order")

        self.assertEqual(stats, {"object_relations": 2, "behaviors": 1, "functions": 1})
        self.assertEqual(
            [(r.source, r.target) for r in data.object_relations],
            [("Order", "OrderDetail"), ("OrderDetail", "Order"), ("Other", "Other")],
        )
        self.assertEqual(data.behaviors[0].related_concept, "Order")
        self.assertEqual(data.behaviors[1].related_concept, "OrderDetail")
        # 去重保序：重复声明的同一概念只留一个
        self.assertEqual(data.functions[0].related_concepts, ["Order", "OrderDetail"])
        self.assertEqual(data.functions[1].related_concepts, ["OrderDetail"])

    def test_未被引用的概念不计入(self) -> None:
        data = OntologyData(concepts=[ConceptItem(name="A")])
        self.assertEqual(
            refs.rename_concept_refs(data, "A", "B"),
            {"object_relations": 0, "behaviors": 0, "functions": 0},
        )

    def test_关系两端同源时只计一条(self) -> None:
        data = OntologyData(object_relations=[ObjectRelationItem(name="Self", source="A", target="A")])
        stats = refs.rename_concept_refs(data, "A", "B")
        self.assertEqual(stats["object_relations"], 1)
        self.assertEqual(data.object_relations[0].source, "B")
        self.assertEqual(data.object_relations[0].target, "B")


class TestRemoveConceptRefs(unittest.TestCase):
    """删除：关系脱钩、行为置空并清空状态跃迁、函数关联概念移除。"""

    def test_清理三类引用(self) -> None:
        data = _data()
        stats = refs.remove_concept_refs(data, "PurchaseOrder")

        self.assertEqual(stats, {"object_relations": 2, "behaviors": 1, "functions": 1})
        self.assertEqual([(r.source, r.target) for r in data.object_relations], [("Other", "Other")])
        behavior = data.behaviors[0]
        self.assertEqual(behavior.related_concept, "")
        self.assertEqual(behavior.from_status, "")
        self.assertEqual(behavior.to_status, "")
        self.assertEqual(data.functions[0].related_concepts, ["OrderDetail"])

    def test_无关条目原样保留(self) -> None:
        data = _data()
        refs.remove_concept_refs(data, "PurchaseOrder")
        self.assertEqual(data.behaviors[1].related_concept, "OrderDetail")
        self.assertEqual(data.functions[1].related_concepts, ["OrderDetail"])


class TestAssertUniqueRelationKeys(unittest.TestCase):
    """改名会改变关系身份键：撞车必须在写盘前拦下。"""

    def test_三元组唯一时通过(self) -> None:
        refs.assert_unique_relation_keys(_data())

    def test_对象关系撞车抛冲突(self) -> None:
        data = OntologyData(object_relations=[
            ObjectRelationItem(name="HasX", source="A", target="B"),
            ObjectRelationItem(name="HasX", source="A", target="B"),
        ])
        with self.assertRaises(ConflictError) as ctx:
            refs.assert_unique_relation_keys(data)
        self.assertIn("对象关系", str(ctx.exception))
        self.assertIn("HasX", str(ctx.exception))

    def test_概念关系三元组重复抛冲突(self) -> None:
        data = OntologyData(concept_relations=[
            ConceptRelationItem(name="A→B", relation_type="SubClassOf", source="A", target="B"),
            ConceptRelationItem(name="A→B", relation_type="SubClassOf", source="A", target="B"),
        ])
        with self.assertRaises(ConflictError) as ctx:
            refs.assert_unique_relation_keys(data)
        self.assertIn("概念关系", str(ctx.exception))

    def test_对称关系概念对撞车抛冲突(self) -> None:
        # 名称不同、三元组不同，但反向概念对撞成同一无序对（等价关系只许一条）
        data = OntologyData(concept_relations=[
            ConceptRelationItem(name="equivAB", relation_type="EquivalentClass", source="A", target="B"),
            ConceptRelationItem(name="equivBA", relation_type="EquivalentClass", source="B", target="A"),
        ])
        with self.assertRaises(ConflictError) as ctx:
            refs.assert_unique_relation_keys(data)
        self.assertIn("对称关系", str(ctx.exception))

    def test_不同类型的对称关系不算撞车(self) -> None:
        data = OntologyData(concept_relations=[
            ConceptRelationItem(name="eq", relation_type="EquivalentClass", source="A", target="B"),
            ConceptRelationItem(name="dj", relation_type="DisjointWith", source="A", target="B"),
        ])
        refs.assert_unique_relation_keys(data)


class _RouterCase(unittest.TestCase):
    """路由接入：直接调用 async handler，隔离 HTTP 层与落盘。"""

    def setUp(self) -> None:
        from routers import concepts as concepts_router

        self.router = concepts_router
        self.saved: list[OntologyData] = []

        async def fake_names(_ontology_id):
            return ("S", "O")

        def fake_save(_sc, _on, data):
            self.saved.append(data)

        for target, value in (
            ("get_ontology_names", fake_names),
            ("save_ontology_data", fake_save),
        ):
            patcher = mock.patch.object(concepts_router, target, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def _run(self, data: OntologyData, func, *args):
        with mock.patch.object(self.router, "load_ontology_data", lambda *_: data):
            return asyncio.run(func(*args))


class TestUpdateConceptCascade(_RouterCase):
    """改名接口：三类引用随概念名一起改，撞车则整体不落盘。"""

    def test_改名级联并落盘(self) -> None:
        data = _data()
        self._run(data, self.router.update_concept, 1, "PurchaseOrder",
                  ConceptItem(name="Order", title="采购订单"))

        self.assertEqual(len(self.saved), 1)
        self.assertEqual(data.object_relations[0].source, "Order")
        self.assertEqual(data.behaviors[0].related_concept, "Order")
        self.assertEqual(data.functions[0].related_concepts, ["Order", "OrderDetail"])

    def test_改名撞车抛冲突且不落盘(self) -> None:
        data = OntologyData(
            concepts=[ConceptItem(name="A"), ConceptItem(name="B")],
            object_relations=[
                ObjectRelationItem(name="HasX", source="A", target="B"),
                ObjectRelationItem(name="HasX", source="D", target="B"),
            ],
        )
        with self.assertRaises(ConflictError):
            self._run(data, self.router.update_concept, 1, "A",
                      ConceptItem(name="D", title="D"))
        self.assertEqual(self.saved, [])

    def test_未改名时不校验存量三元组(self) -> None:
        # 存量数据可能已有历史重复；仅编辑属性/中文名不得被拦下
        data = OntologyData(
            concepts=[ConceptItem(name="A", title="旧中文名")],
            object_relations=[
                ObjectRelationItem(name="HasX", source="A", target="B"),
                ObjectRelationItem(name="HasX", source="A", target="B"),
            ],
            functions=[FunctionItem(name="fn", related_concepts=["A", "A"])],
        )
        self._run(data, self.router.update_concept, 1, "A",
                  ConceptItem(name="A", title="新中文名"))
        self.assertEqual(len(self.saved), 1)
        self.assertEqual(data.functions[0].related_concepts, ["A", "A"])


class TestDeleteConceptCascade(_RouterCase):
    """删除接口：三类引用一次清干净。"""

    def test_删除概念清理引用(self) -> None:
        data = _data()
        self._run(data, self.router.delete_concept, 1, "PurchaseOrder")

        self.assertEqual([c.name for c in data.concepts], ["OrderDetail"])
        self.assertEqual([(r.source, r.target) for r in data.object_relations], [("Other", "Other")])
        self.assertEqual(data.behaviors[0].related_concept, "")
        self.assertEqual(data.behaviors[0].from_status, "")
        self.assertEqual(data.functions[0].related_concepts, ["OrderDetail"])
        self.assertEqual(len(self.saved), 1)


if __name__ == "__main__":
    unittest.main()
