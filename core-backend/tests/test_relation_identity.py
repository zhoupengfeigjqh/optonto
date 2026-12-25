"""关系行身份口径（2026-12-12）：关系名允许重复，唯一性与定位以三元组为准。

覆盖：
- 同一 (源, 名, 目标) 重复 → 400；同名但端点不同 → 允许共存；
- 改名到自身（exclude_key 等于新键）不误判重名；
- 三元组定位在同名多行中命中正确的一行，缺失 → 404；
- 部署合并去重键：关系节用三元组，其余节仍用 name（防止"允许重名"变成静默丢行）。

运行：
    cd core-backend && python -m pytest tests/test_relation_identity.py -q
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from errors import ConflictError, NotFoundError  # noqa: E402
from routers.deploy import merge_section_key  # noqa: E402
from schemas import ConceptItem, ConceptRelationItem, ObjectRelationItem, OntologyData  # noqa: E402
from services.entity_crud import ensure_unique_relation, find_index_relation  # noqa: E402
from services.validators import validate_object_property_consistency  # noqa: E402


def _rel(source: str, name: str, target: str, **kwargs) -> ObjectRelationItem:
    base = dict(
        name=name, source=source, target=target, cardinality="1..1 : 1..*",
        source_attr="id", target_attr="id", description="",
    )
    base.update(kwargs)
    return ObjectRelationItem(**base)


class EnsureUniqueRelationTest(unittest.TestCase):
    def test_同三元组重复抛400(self):
        items = [_rel("PurchaseOrder", "HasOrderDetail", "OrderDetail")]
        with self.assertRaises(ConflictError):
            ensure_unique_relation(
                items, "PurchaseOrder", "HasOrderDetail", "OrderDetail", "关系")

    def test_同名不同源允许共存(self):
        items = [_rel("PurchaseOrder", "HasOrderDetail", "OrderDetail")]
        # 不抛异常即通过：销售订单也可以拥有订单行
        ensure_unique_relation(items, "SalesOrder", "HasOrderDetail", "OrderDetail", "关系")

    def test_同名不同目标允许共存(self):
        items = [_rel("PurchaseOrder", "HasOrderDetail", "OrderDetail")]
        ensure_unique_relation(items, "PurchaseOrder", "HasOrderDetail", "PurchaseDetail", "关系")

    def test_改自身不误判重名(self):
        items = [_rel("PurchaseOrder", "HasOrderDetail", "OrderDetail")]
        ensure_unique_relation(
            items, "PurchaseOrder", "HasOrderDetail", "OrderDetail", "关系",
            exclude_key=("PurchaseOrder", "HasOrderDetail", "OrderDetail"),
        )


class FindIndexRelationTest(unittest.TestCase):
    def test_同名多行中命中正确一行(self):
        items = [
            _rel("PurchaseOrder", "HasOrderDetail", "OrderDetail"),
            _rel("SalesOrder", "HasOrderDetail", "OrderDetail"),
        ]
        self.assertEqual(
            find_index_relation(items, "SalesOrder", "HasOrderDetail", "OrderDetail", "关系"), 1)

    def test_缺失抛404(self):
        items = [_rel("PurchaseOrder", "HasOrderDetail", "OrderDetail")]
        with self.assertRaises(NotFoundError):
            find_index_relation(items, "SalesOrder", "HasOrderDetail", "OrderDetail", "关系")


class MergeSectionKeyTest(unittest.TestCase):
    def test_关系节用三元组(self):
        a = _rel("PurchaseOrder", "HasOrderDetail", "OrderDetail")
        b = _rel("SalesOrder", "HasOrderDetail", "OrderDetail")
        self.assertNotEqual(
            merge_section_key("object_relations", a), merge_section_key("object_relations", b))

    def test_概念关系节用三元组(self):
        a = ConceptRelationItem(name="EquivalentClass", source="A", target="B")
        b = ConceptRelationItem(name="EquivalentClass", source="C", target="D")
        self.assertNotEqual(
            merge_section_key("concept_relations", a),
            merge_section_key("concept_relations", b))

    def test_概念节仍用name(self):
        self.assertEqual(merge_section_key("concepts", ConceptItem(name="PurchaseOrder")), "PurchaseOrder")


class ObjectPropertyConsistencyTest(unittest.TestCase):
    """关系名即对象属性名：同名行视为同一属性的多处使用，特征必须一致。"""

    def _data(self, *rows: ObjectRelationItem) -> OntologyData:
        return OntologyData(object_relations=list(rows))

    def test_同名同特征不同源通过(self):
        data = self._data(_rel("PurchaseOrder", "HasOrderDetail", "OrderDetail"))
        # 销售订单复用同一对象属性：属性特征相同即可
        validate_object_property_consistency(
            _rel("SalesOrder", "HasOrderDetail", "OrderDetail"), data)

    def test_同名基数不一致抛409(self):
        data = self._data(_rel("PurchaseOrder", "HasOrderDetail", "OrderDetail"))
        with self.assertRaises(ConflictError) as ctx:
            validate_object_property_consistency(
                _rel("SalesOrder", "HasOrderDetail", "OrderDetail", cardinality="1..* : 1..*"), data)
        self.assertIn("基数", str(ctx.exception))
        self.assertIn("HasOrderDetail", str(ctx.exception))

    def test_同名中文名不一致抛409(self):
        data = self._data(_rel("PurchaseOrder", "HasOrderDetail", "OrderDetail", title="拥有订单行"))
        with self.assertRaises(ConflictError) as ctx:
            validate_object_property_consistency(
                _rel("SalesOrder", "HasOrderDetail", "OrderDetail", title="包含明细"), data)
        self.assertIn("中文名", str(ctx.exception))

    def test_同名关系类型不一致抛409(self):
        data = self._data(_rel("PurchaseOrder", "HasOrderDetail", "OrderDetail", relation_type=["Asymmetric"]))
        with self.assertRaises(ConflictError) as ctx:
            validate_object_property_consistency(
                _rel("SalesOrder", "HasOrderDetail", "OrderDetail", relation_type=["Transitive"]), data)
        self.assertIn("关系类型", str(ctx.exception))

    def test_关系类型顺序不同不算冲突(self):
        data = self._data(_rel("PurchaseOrder", "HasOrderDetail", "OrderDetail",
                               relation_type=["Asymmetric", "Transitive"]))
        validate_object_property_consistency(
            _rel("SalesOrder", "HasOrderDetail", "OrderDetail",
                 relation_type=["Transitive", "Asymmetric"]), data)

    def test_不同关系名互不影响(self):
        data = self._data(_rel("PurchaseOrder", "HasOrderDetail", "OrderDetail", cardinality="1..1 : 1..*"))
        validate_object_property_consistency(
            _rel("SalesOrder", "HasLine", "OrderLine", cardinality="1..* : 1..*"), data)

    def test_更新自身不误判(self):
        data = self._data(_rel("PurchaseOrder", "HasOrderDetail", "OrderDetail", cardinality="1..1 : 1..*"))
        # 改自身基数时，排除自身后无同名他行 → 通过
        validate_object_property_consistency(
            _rel("PurchaseOrder", "HasOrderDetail", "OrderDetail", cardinality="1..* : 1..*"),
            data, exclude_key=("PurchaseOrder", "HasOrderDetail", "OrderDetail"))


if __name__ == "__main__":
    unittest.main()
