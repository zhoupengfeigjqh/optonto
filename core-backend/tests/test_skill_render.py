"""技能确定性渲染（services/skill_render.py）单测。

覆盖三节结构：
- 三节标题与顺序固定、空集合仍输出三节；
- 概念表恒为 3 列（中文名/英文名/描述），描述缺失落 ``-``；
- 概念属性按概念分组、表恒为 4 列（中文名/英文名/类型/约束），使用有效属性（含继承与收窄）；
- 对象关系表恒为 3 列（概念左/关系名（中文名）·基数/概念右），方向不反转、不出现行为；
- 表格竖线转义、幂等（同样输入逐字节一致）；
- frontmatter 仅 name/description，简介可自动推导、可含冒号与引号。

不读真实本体文件（fixture 内联构造），避免测试与 .data 数据耦合。
"""

import hashlib
import re
import unittest

from schemas import (
    AttributeItem,
    ConceptItem,
    ConstraintItem,
    OntologyData,
    ObjectRelationItem,
)
from services import skill_render


def _data() -> OntologyData:
    """3 概念（其一无属性、其一描述为空）、3 条属性（含约束）、2 条方向相反的对象关系。"""
    return OntologyData(
        concepts=[
            ConceptItem(
                name="RawMaterial",
                title="原材料",
                description="原材料主数据",
                attributes=[
                    AttributeItem(
                        name="rawMaterialId", title="原材料ID", type="string",
                        constraint=ConstraintItem(required=True, unique=True),
                    ),
                    AttributeItem(
                        name="availableStock", title="可用库存", type="integer",
                        constraint=ConstraintItem(min=0),
                    ),
                ],
            ),
            ConceptItem(
                name="PurchaseRecord",
                title="采购记录",
                description="",
                attributes=[
                    AttributeItem(
                        name="status", title="状态", type="string",
                        constraint=ConstraintItem(enum=["草稿", "已提交"]),
                    ),
                ],
            ),
            ConceptItem(name="CustomerOrder", title="客户订单", description="客户下达的订单"),
        ],
        object_relations=[
            ObjectRelationItem(name="RecordsRawMaterial", title="记录原材料", source="PurchaseRecord",
                         target="RawMaterial", cardinality="1..* : 1..1"),
            ObjectRelationItem(name="ContainsPurchaseRecord", title="包含采购记录", source="CustomerOrder",
                         target="PurchaseRecord", cardinality="1..1 : 1..*"),
        ],
    )


def _content(data: OntologyData | None = None, **kwargs) -> str:
    return skill_render.render_skill(
        data or _data(),
        skill_name=kwargs.pop("skill_name", "demo-skill"),
        description=kwargs.pop("description", "自定义简介"),
        ontology_name=kwargs.pop("ontology_name", "原材料采购"),
        scenario_name=kwargs.pop("scenario_name", "生产调度"),
    )


def _sections(content: str) -> list[str]:
    return [line for line in content.splitlines() if line.startswith("## ")]


def _cells(row: str) -> list[str]:
    """按**未转义**的竖线切分（单元格内的 ``\\|`` 视为普通字符）。"""
    return re.split(r"(?<!\\)\|", row)


def _table_rows(content: str, header_first_line: str, start_after: str | None = None) -> list[str]:
    """取指定表头后的数据行（去掉表头与分隔行）。"""
    lines = content.splitlines()
    offset = lines.index(start_after) if start_after else 0
    start = lines.index(header_first_line, offset)
    rows: list[str] = []
    for line in lines[start + 2:]:
        if not line.startswith("|"):
            break
        rows.append(line)
    return rows


class SectionCase(unittest.TestCase):
    def test_three_sections_in_fixed_order(self):
        self.assertEqual(_sections(_content()), list(skill_render.SECTION_TITLES))

    def test_empty_ontology_keeps_three_sections(self):
        content = _content(OntologyData(), description="")
        self.assertEqual(_sections(content), list(skill_render.SECTION_TITLES))
        self.assertEqual(
            content,
            "---\n"
            "name: demo-skill\n"
            'description: "《生产调度》/《原材料采购》本体技能：0 个概念、0 个属性、0 条对象关系"\n'
            "---\n"
            "\n"
            "# 原材料采购本体技能\n"
            "\n"
            "## 1 本体概念\n"
            "\n"
            "-\n"
            "\n"
            "## 2 本体概念属性\n"
            "\n"
            "-\n"
            "\n"
            "## 3 本体对象关系\n"
            "\n"
            "-\n"
            "\n"
            "共 0 个概念、0 个属性、0 条对象关系。\n",
        )

    def test_frontmatter_only_name_and_description(self):
        head = _content().split("---")[1]
        self.assertIn("name: demo-skill", head)
        self.assertIn("description:", head)
        self.assertNotIn("metadata", head)

    def test_no_behavior_function_or_rule_output(self):
        content = _content()
        for keyword in ("行为", "函数", "规则"):
            self.assertNotIn(keyword, content)


class ConceptCase(unittest.TestCase):
    def test_concept_table_three_columns(self):
        rows = _table_rows(_content(), skill_render.CONCEPT_TABLE_HEADER[0])
        self.assertEqual(len(rows), 3)
        for row in rows:
            self.assertEqual(len(_cells(row)), 5)  # 首尾空串 + 3 列

    def test_concept_fields_rendered(self):
        content = _content()
        self.assertIn("| 原材料 | RawMaterial | 原材料主数据 |", content)
        self.assertIn("| 采购记录 | PurchaseRecord | - |", content)  # 描述为空落占位符
        self.assertIn("| 客户订单 | CustomerOrder | 客户下达的订单 |", content)

    def test_pipe_and_newline_escaped(self):
        data = _data()
        data.concepts[0].description = "主数据|含竖线\n（换行）"
        row = _table_rows(_content(data), skill_render.CONCEPT_TABLE_HEADER[0])[0]
        self.assertEqual(len(_cells(row)), 5)
        self.assertIn("主数据\\|含竖线", row)
        self.assertNotIn("\n", row)


class AttributeCase(unittest.TestCase):
    def test_attributes_grouped_under_each_concept(self):
        content = _content()
        for concept in _data().concepts:
            self.assertIn(f"### {concept.name}（{concept.title}）", content)
        # 无属性的概念仍保留标题，正文落占位符
        self.assertIn("### CustomerOrder（客户订单）\n\n-\n", content)

    def test_attribute_table_four_columns(self):
        content = _content()
        rows = _table_rows(
            content, skill_render.ATTRIBUTE_TABLE_HEADER[0],
            start_after="### RawMaterial（原材料）",
        )
        self.assertEqual(len(rows), 2)
        for row in rows:
            self.assertEqual(len(_cells(row)), 6)  # 首尾空串 + 4 列

    def test_attribute_fields_and_constraint_text(self):
        content = _content()
        self.assertIn("| 原材料ID | rawMaterialId | string | 唯一；必填 |", content)
        self.assertIn("| 可用库存 | availableStock | integer | 范围=0.0~+∞ |", content)
        self.assertIn("| 状态 | status | string | 枚举=[草稿, 已提交] |", content)

    def test_attribute_without_constraint_renders_dash(self):
        data = OntologyData(
            concepts=[ConceptItem(
                name="Item", title="物料",
                attributes=[AttributeItem(name="code", title="编码", type="string")],
            )],
        )
        self.assertIn("| 编码 | code | string | - |", _content(data))

    def test_inherited_attributes_are_merged_and_narrowed(self):
        data = OntologyData(
            concepts=[
                ConceptItem(
                    name="Order", title="订单",
                    attributes=[AttributeItem(
                        name="status", title="状态", type="string",
                        constraint=ConstraintItem(enum=["draft", "submitted", "closed"]),
                    )],
                ),
                ConceptItem(
                    name="DraftOrder", title="草稿订单", sub_class_of="Order",
                    attribute_restrictions={"status": {"enum": ["draft", "submitted"]}},
                ),
            ],
        )
        content = _content(data)
        block = content.split("### DraftOrder（草稿订单）")[1].split("## 3")[0]
        self.assertIn("| 状态 | status | string | 枚举=[draft, submitted] |", block)
        self.assertIn("2 个属性", content)

    def test_constraint_pipe_escaped(self):
        data = OntologyData(
            concepts=[ConceptItem(
                name="Item", title="物料",
                attributes=[AttributeItem(
                    name="code", title="编码", type="string",
                    constraint=ConstraintItem(pattern="a|b"),
                )],
            )],
        )
        row = _table_rows(_content(data), skill_render.ATTRIBUTE_TABLE_HEADER[0])[0]
        self.assertEqual(len(_cells(row)), 6)
        self.assertIn("模式=a\\|b", row)


class RelationCase(unittest.TestCase):
    def test_relation_rows_have_three_cells(self):
        rows = _table_rows(_content(), skill_render.OBJECT_RELATION_TABLE_HEADER[0])
        self.assertEqual(len(rows), 2)
        for row in rows:
            self.assertEqual(len(_cells(row)), 5)  # 首尾空串 + 3 列

    def test_relation_row_format(self):
        rows = _table_rows(_content(), skill_render.OBJECT_RELATION_TABLE_HEADER[0])
        self.assertIn(
            "| PurchaseRecord（采购记录） | RecordsRawMaterial（记录原材料）·1..* : 1..1 | RawMaterial（原材料） |",
            rows[0],
        )

    def test_direction_not_reversed(self):
        row = _table_rows(_content(), skill_render.OBJECT_RELATION_TABLE_HEADER[0])[1]
        self.assertLess(row.index("CustomerOrder（客户订单）"), row.index("PurchaseRecord（采购记录）"))

    def test_unknown_concept_marked_with_dash_title(self):
        data = OntologyData(
            concepts=[ConceptItem(name="A", title="甲")],
            object_relations=[ObjectRelationItem(name="LinksB", source="A", target="Ghost")],
        )
        row = _table_rows(_content(data), skill_render.OBJECT_RELATION_TABLE_HEADER[0])[0]
        self.assertIn("Ghost（-）", row)

    def test_pipe_and_newline_escaped(self):
        data = _data()
        data.object_relations[0].title = "记录|原材料\n（含竖线）"
        row = _table_rows(_content(data), skill_render.OBJECT_RELATION_TABLE_HEADER[0])[0]
        self.assertEqual(len(_cells(row)), 5)
        self.assertIn("记录\\|原材料", row)
        self.assertNotIn("\n", row)

    def test_stats_line_counts(self):
        self.assertIn("共 3 个概念、3 个属性、2 条对象关系。", _content())


class DescriptionCase(unittest.TestCase):
    def test_default_description_uses_counts(self):
        content = _content(description=None)
        self.assertIn("《生产调度》/《原材料采购》本体技能：3 个概念、3 个属性、2 条对象关系", content)

    def test_given_description_is_quoted_for_yaml(self):
        content = _content(description='用户写的：含冒号"与引号"')
        self.assertIn('description: "用户写的：含冒号\\"与引号\\""', content)


class DeterminismCase(unittest.TestCase):
    def test_same_input_same_bytes(self):
        digests = {hashlib.sha256(_content().encode("utf-8")).hexdigest() for _ in range(10)}
        self.assertEqual(len(digests), 1)

    def test_output_ends_with_single_newline(self):
        content = _content()
        self.assertTrue(content.endswith("。\n"))
        self.assertFalse(content.endswith("\n\n"))


if __name__ == "__main__":
    unittest.main()
