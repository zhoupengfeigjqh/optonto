"""本体生成模板（`.data/templates/onto_template.yaml`）的契约测试。

模板是「AI 生成本体」的结构基线，必须同时满足：
1. 可被 ``OntologyData`` 解析为完整字典；
2. 通过保存期跨字段校验（概念/关系/行为/规则）；
3. 行为与函数的 ``response`` 只描述业务数据（统一信封由系统包装），
   返回数组的行为使用 ``result`` 字段而不是根数组。
"""

import sys
import unittest
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from schemas import OntologyData, parse_cardinality  # noqa: E402
from services import slice_yaml_sections, validators  # noqa: E402
from services.behavior_response import validate_behavior_response  # noqa: E402
from services.inheritance import effective_map  # noqa: E402
from services.thread_store import template_sections  # noqa: E402

TEMPLATE_PATH = Path(__file__).resolve().parent.parent.parent / ".data" / "templates" / "onto_template.yaml"

# 与 routers/deploy.py 的合并节保持一致（securities/data_engines 不进需求生成链路）
EXPECTED_SECTIONS = [
    "metadata", "concepts", "concept_relations", "object_relations",
    "functions", "behaviors", "rules",
]


class TestOntologyTemplate(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.text = TEMPLATE_PATH.read_text(encoding="utf-8")
        cls.data = OntologyData(**yaml.safe_load(cls.text))
        cls.attrs = {
            concept: {row.name: row.attribute for row in rows}
            for concept, rows in effective_map(cls.data.concepts).items()
        }

    def test_一级目录与生成链路一致(self) -> None:
        self.assertEqual(template_sections(), EXPECTED_SECTIONS)
        full = yaml.safe_load(self.text)
        for key in EXPECTED_SECTIONS:
            self.assertEqual(yaml.safe_load(slice_yaml_sections(self.text, [key])), {key: full[key]})

    def test_示例值与有效属性约束一致(self) -> None:
        for attrs in self.attrs.values():
            for attr in attrs.values():
                constraint = attr.constraint
                if constraint and constraint.pattern:
                    self.assertRegex(attr.example, constraint.pattern)
                if constraint and constraint.enum:
                    self.assertIn(attr.example, constraint.enum)

    def test_直接连接的唯一端与基数一致(self) -> None:
        for rel in self.data.object_relations:
            source = self.attrs[rel.source][rel.source_attr].constraint
            target = self.attrs[rel.target][rel.target_attr].constraint
            parsed = parse_cardinality(rel.cardinality)
            self.assertIsNotNone(parsed, rel.name)
            (_, source_max), (_, target_max) = parsed
            self.assertEqual(bool(source and source.unique), source_max == 1, rel.name)
            self.assertEqual(bool(target and target.unique), target_max == 1, rel.name)

    def test_跨字段校验全部通过(self) -> None:
        for concept in self.data.concepts:
            validators.validate_status_attribute(concept.attributes)
            validators.validate_sub_class_of(concept, self.data)
            validators.validate_restrictions(concept, self.data)
        for behavior in self.data.behaviors:
            validators.validate_behavior_status(behavior, self.data)
            validate_behavior_response(behavior)
        for relation in self.data.object_relations:
            validators.validate_object_relation(relation, self.data)
        for relation in self.data.concept_relations:
            validators.validate_concept_relation(relation, self.data, exclude_name=relation.name)
        for function in self.data.functions:
            validators.validate_function_concepts(function, self.data)
        for rule in self.data.rules:
            validators.validate_related_functions(rule, self.data)
            validators.validate_rule_design(rule, self.data)

    def test_行为返回只描述业务数据(self) -> None:
        # 模板以「创建类 command」承载 result 数组示例（见模板 behaviors 段注释：
        # 形态由数据库操作语义决定，不按 query/command 二分），故不按 op_type 筛选。
        array_results = [b for b in self.data.behaviors if "result" in b.response]
        self.assertTrue(array_results, "模板应保留一个返回 result 数组的行为示例")
        for behavior in self.data.behaviors:
            self.assertNotIn("code", behavior.response)
            self.assertNotIn("data", behavior.response)
        for behavior in array_results:
            self.assertEqual(behavior.response["result"]["type"], "array")
            self.assertIn("items", behavior.response["result"])
            fields = behavior.response["result"]["items"]["properties"]
            self.assertEqual(
                {name: spec["type"] for name, spec in fields.items()},
                {name: attr.type for name, attr in self.attrs[behavior.related_concept].items()},
                behavior.name,
            )

    def test_函数返回只描述业务数据(self) -> None:
        for function in self.data.functions:
            for wrapper in ("success", "data", "error", "result"):
                self.assertNotIn(wrapper, function.response)
        validations = [f for f in self.data.functions if f.type == "VALIDATION"]
        self.assertTrue(validations, "模板应保留一个 VALIDATION 函数示例")
        for function in validations:
            self.assertIn("pass", function.response)
            self.assertIn("reason", function.response)
            self.assertEqual(function.response["pass"]["type"], "boolean")
            self.assertEqual(function.response["reason"]["type"], "string")

    def test_模板含查询行为样例(self) -> None:
        """query 有专属硬规则（至少一个 required 参数、返回 result、无状态跃迁），模板须给出样例。"""
        queries = [b for b in self.data.behaviors if b.op_type == "query"]
        self.assertTrue(queries, "模板应保留一个 query 行为样例")
        for behavior in queries:
            self.assertIn("result", behavior.response)
            self.assertEqual(behavior.from_status, "")
            self.assertEqual(behavior.to_status, "")
            required = [
                name
                for name, spec in (behavior.params or {}).items()
                if isinstance(spec, dict) and spec.get("required")
            ]
            self.assertTrue(required, f"{behavior.name} 应至少有一个 required 参数")

    def test_规则示范单计算函数和多函数判断(self) -> None:
        functions = {fn.name: fn for fn in self.data.functions}
        examples = []
        for rule in self.data.rules:
            self.assertTrue(rule.related_functions)
            examples.append([functions[name].type for name in rule.related_functions])
            for name in rule.related_functions:
                self.assertTrue(any(f"{name}.{field}" in rule.description for field in functions[name].response), rule.name)
        self.assertIn(["CALCULATION"], examples)
        self.assertTrue(any(len(types) > 1 for types in examples))

    def test_命令行为区分状态跃迁与静态资料更新(self) -> None:
        static_updates = []
        transitions = []
        for behavior in self.data.behaviors:
            if behavior.op_type != "command":
                continue
            status_enum = validators.status_enum_of(self.data, behavior.related_concept)
            if not status_enum:
                self.assertEqual((behavior.from_status, behavior.to_status), ("", ""))
                static_updates.append(behavior.name)
                continue
            if not behavior.from_status and not behavior.to_status:
                continue
            transitions.append(behavior.name)
            self.assertIn(behavior.to_status, status_enum)
            if not behavior.from_status:
                self.assertEqual(behavior.to_status, status_enum[0])
            else:
                self.assertIn(behavior.from_status, status_enum)
        self.assertTrue(static_updates)
        self.assertTrue(transitions)


if __name__ == "__main__":
    unittest.main()
