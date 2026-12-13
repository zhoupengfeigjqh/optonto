"""技能确定性渲染（services/skill_render.py）单测。

覆盖（spec 014 / tasks T003–T009）：
- 四节标题与顺序固定、空集合仍输出四节；
- 五元组列数恒为 5、行为按 concept 分组、无行为概念落 ``-``、方向不反转；
- 行为/函数/规则条目数与字段齐全、op_type 空按 query、函数不是独立工具；
- **不输出输入参数/输出结构**（2026-12-10 口径）、表格竖线转义、幂等（同样输入逐字节一致）；
- frontmatter 仅 name/description，简介可自动推导、可含冒号与引号。

不读真实本体文件（fixture 内联构造），避免测试与 .data 数据耦合。
"""

import hashlib
import json
import re
import unittest

from schemas import (
    BehaviorItem,
    ConceptItem,
    FunctionItem,
    OntologyData,
    ObjectRelationItem,
    RuleDesignItem,
    RuleItem,
)
from services import skill_render


def _data() -> OntologyData:
    """3 概念（其一无行为）、2 关系（方向相反）、3 行为（含空 op_type）、1 函数、2 规则。"""
    return OntologyData(
        concepts=[
            ConceptItem(name="RawMaterial", title="原材料"),
            ConceptItem(name="PurchaseRecord", title="采购记录"),
            ConceptItem(name="CustomerOrder", title="客户订单"),
        ],
        object_relations=[
            ObjectRelationItem(name="RecordsRawMaterial", title="记录原材料", source="PurchaseRecord",
                         target="RawMaterial", cardinality="N:1"),
            ObjectRelationItem(name="ContainsPurchaseRecord", title="包含采购记录", source="CustomerOrder",
                         target="PurchaseRecord", cardinality="1:N"),
        ],
        behaviors=[
            BehaviorItem(name="CreatePurchaseRecord", title="创建采购单", related_concept="PurchaseRecord",
                         op_type="command", description="创建一笔采购记录",
                         params={"rawMaterialId": {"type": "string", "required": True}},
                         response={"result": {"type": "array"}}),
            BehaviorItem(name="QueryPurchaseRecords", title="查询采购记录", related_concept="PurchaseRecord",
                         op_type="", description="按条件查询采购记录"),
            BehaviorItem(name="QueryRawMaterials", title="查询原材料", related_concept="RawMaterial",
                         op_type="query", description="查询原材料主数据"),
        ],
        functions=[
            FunctionItem(name="checkRawMaterialUnit", title="校验单位一致性", type="VALIDATION",
                         description="校验原材料存在且单位一致",
                         related_concepts=["PurchaseRecord", "RawMaterial"],
                         params={"rawMaterialId": {"type": "string", "required": True}},
                         response={"pass": {"type": "boolean"}}),
        ],
        rules=[
            RuleItem(name="V01_UnitConsistency", title="单位一致性", behavior="CreatePurchaseRecord",
                     position="前置", related_functions=["checkRawMaterialUnit"],
                     data_supplements=["QueryPurchaseRecords", "QueryRawMaterials"],
                     description="创建采购单前校验单位",
                     rule_design=RuleDesignItem(pass_message="单位一致，允许创建",
                                                fail_message="单位不一致，禁止创建")),
            # 无关联函数、无 rule_design：验证占位符口径
            RuleItem(name="V02_NoDesign", title="", behavior="QueryRawMaterials", position=""),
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


def _relation_rows(content: str) -> list[str]:
    """取五元组表的数据行（去掉表头与分隔行）。"""
    lines = content.splitlines()
    start = lines.index(skill_render.OBJECT_RELATION_TABLE_HEADER[0])
    rows: list[str] = []
    for line in lines[start + 2:]:
        if not line.startswith("|"):
            break
        rows.append(line)
    return rows


class SectionCase(unittest.TestCase):
    def test_four_sections_in_fixed_order(self):
        self.assertEqual(_sections(_content()), list(skill_render.SECTION_TITLES))

    def test_empty_ontology_keeps_four_sections(self):
        content = _content(OntologyData(), description="")
        self.assertEqual(_sections(content), list(skill_render.SECTION_TITLES))
        self.assertEqual(
            content,
            "---\n"
            "name: demo-skill\n"
            'description: "《生产调度》/《原材料采购》本体技能：0 条对象关系、0 个行为、0 个函数、0 条规则"\n'
            "---\n"
            "\n"
            "# 原材料采购本体技能\n"
            "\n"
            "## 1 本体关系网络（五元组）\n"
            "\n"
            "-\n"
            "\n"
            "共 0 个概念、0 条对象关系、0 个行为。\n"
            "\n"
            "## 2 本体行为定义（关联概念）\n"
            "\n"
            "-\n"
            "\n"
            "## 3 本体函数定义（关联概念）\n"
            "\n"
            "-\n"
            "\n"
            "## 4 本体规则定义（关联函数）\n"
            "\n"
            "-\n",
        )

    def test_frontmatter_only_name_and_description(self):
        head = _content().split("---")[1]
        self.assertIn("name: demo-skill", head)
        self.assertIn("description:", head)
        self.assertNotIn("metadata", head)


class RelationCase(unittest.TestCase):
    def test_quintuple_rows_have_five_cells(self):
        rows = _relation_rows(_content())
        self.assertEqual(len(rows), 2)
        for row in rows:
            self.assertEqual(len(_cells(row)), 7)  # 首尾空串 + 5 列

    def test_behaviors_grouped_by_concept_in_ontology_order(self):
        rows = _relation_rows(_content())
        # PurchaseRecord 上挂 2 个行为（command 先、query 后，按本体顺序）
        self.assertIn("CreatePurchaseRecord；QueryPurchaseRecords", rows[0])
        self.assertIn("QueryRawMaterials", rows[0])

    def test_concept_without_behavior_renders_dash(self):
        rows = _relation_rows(_content())
        parts = rows[1].split("|")
        self.assertEqual(parts[1].strip(), "-")          # 左端行为（CustomerOrder 无行为）
        self.assertEqual(parts[2].strip(), "CustomerOrder（客户订单）")

    def test_relation_label_has_title_and_cardinality(self):
        self.assertIn("RecordsRawMaterial（记录原材料）·N:1", _relation_rows(_content())[0])

    def test_direction_not_reversed(self):
        row = _relation_rows(_content())[1]
        self.assertLess(row.index("CustomerOrder（客户订单）"), row.index("PurchaseRecord（采购记录）"))

    def test_pipe_and_newline_escaped(self):
        data = _data()
        data.object_relations[0].title = "记录|原材料\n（含竖线）"
        row = _relation_rows(_content(data))[0]
        self.assertEqual(len(_cells(row)), 7)
        self.assertIn("记录\\|原材料", row)
        self.assertNotIn("\n", row)


class BehaviorCase(unittest.TestCase):
    def test_every_behavior_rendered(self):
        content = _content()
        for behavior in _data().behaviors:
            self.assertIn(f"### {behavior.name}（{behavior.title}）", content)

    def test_empty_op_type_renders_query(self):
        content = _content()
        block = content.split("### QueryPurchaseRecords（查询采购记录）")[1]
        self.assertIn("query（查询类）", block)

    def test_behavior_fields_complete(self):
        block = _content().split("### CreatePurchaseRecord（创建采购单）")[1]
        for label in ("所属概念", "类型", "行为描述", "执行方式"):
            self.assertIn(f"- **{label}**", block)
        self.assertIn("直接调用同名 MCP 工具 `CreatePurchaseRecord`", block)

    def test_params_and_response_not_rendered(self):
        """2026-12-10 口径：技能不输出输入参数与输出结构（只保留定义与关联概念）。"""
        content = _content()
        for label in ("输入参数", "输出结构"):
            self.assertNotIn(f"- **{label}**", content)
        self.assertNotIn("```json", content)
        # 参数里的字段名也不得漏进正文（防止整段 JSON 被换种写法塞回来）
        self.assertNotIn("rawMaterialId", content)


class FunctionCase(unittest.TestCase):
    def test_function_rendered_with_type_and_concepts(self):
        block = _content().split("### checkRawMaterialUnit（校验单位一致性）")[1]
        self.assertIn("VALIDATION（校验型）", block)
        self.assertIn("PurchaseRecord（采购记录）、RawMaterial（原材料）", block)
        self.assertIn("由关联规则在行为执行时自动调用", block)
        for label in ("输入参数", "输出结构"):
            self.assertNotIn(f"- **{label}**", block)

    def test_unknown_type_and_empty_concepts_render_dash(self):
        data = OntologyData(
            functions=[FunctionItem(name="fnUnknown", type="", related_concepts=[])],
        )
        content = _content(data)
        block = content.split("### fnUnknown")[1]
        self.assertIn("- **类型**：-", block)
        self.assertIn("- **关联概念**：-", block)


class RuleCase(unittest.TestCase):
    def test_rule_fields_and_verbatim_messages(self):
        block = _content().split("### V01_UnitConsistency（单位一致性）")[1]
        self.assertIn("前置（行为执行前校验）", block)
        self.assertIn("- **所属行为**：CreatePurchaseRecord", block)
        self.assertIn("- **关联函数**：checkRawMaterialUnit", block)
        self.assertIn("- **数据补充**：QueryPurchaseRecords、QueryRawMaterials", block)
        self.assertIn("  - 通过：单位一致，允许创建", block)
        self.assertIn("  - 不通过：单位不一致，禁止创建", block)

    def test_rule_without_design_or_functions_renders_dash(self):
        block = _content().split("### V02_NoDesign")[1]
        self.assertIn("- **触发位置**：-", block)
        self.assertIn("- **关联函数**：-", block)
        self.assertIn("  - 通过：-", block)
        self.assertIn("  - 不通过：-", block)


class DescriptionCase(unittest.TestCase):
    def test_default_description_uses_counts(self):
        content = _content(description=None)
        self.assertIn("《生产调度》/《原材料采购》本体技能：2 条对象关系、3 个行为、1 个函数、2 条规则", content)

    def test_given_description_is_quoted_for_yaml(self):
        content = _content(description='用户写的：含冒号"与引号"')
        self.assertIn('description: "用户写的：含冒号\\"与引号\\""', content)


class DeterminismCase(unittest.TestCase):
    def test_same_input_same_bytes(self):
        digests = {hashlib.sha256(_content().encode("utf-8")).hexdigest() for _ in range(10)}
        self.assertEqual(len(digests), 1)

    def test_output_ends_with_single_newline(self):
        content = _content()
        self.assertTrue(content.endswith("-\n") or content.endswith("`\n"))
        self.assertFalse(content.endswith("\n\n"))


if __name__ == "__main__":
    unittest.main()
