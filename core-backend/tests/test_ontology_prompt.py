"""本体生成 / 需求分析提示词的「可格式化 + 关键口径」回归测试。

提示词是纯文本资产，最容易被改坏且没有编译期保护：占位符不匹配会让生成端点直接 500，
口径冲突（如 from_status 空串）会让模型产出被保存期校验拒绝的 YAML。这里锁住几条关键约束；
人机定稿提示词已按阶段分片（稳定前缀 + 阶段片段 + 焦点），共享规则单点在 shared_rules。

运行：
    cd core-backend && python -m pytest tests/test_ontology_prompt.py -q
"""

import json
import re
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from prompts.analysis import ANALYSIS_STABLE_PROMPT, VALIDATION_PROMPT_TEMPLATE  # noqa: E402
from prompts.context_summary import CONTEXT_SUMMARY_SYSTEM_PROMPT  # noqa: E402
from prompts.rule_design_generate import RULE_DESIGN_GENERATE_PROMPT  # noqa: E402
from prompts.shared_rules import (  # noqa: E402
    RULE_BEHAVIOR_PARAMS,
    RULE_CQ_COVERAGE,
    RULE_INHERITANCE_CHAIN,
    RULE_OBJECT_DIRECTION,
)
from prompts.stages import STAGES, build_stage_prompt  # noqa: E402
from prompts.ontology_generate import (  # noqa: E402
    ONTOLOGY_GENERATE_PROMPT_TEMPLATE,
    ONTOLOGY_GENERATE_SYSTEM_PROMPT,
)
from schemas import OntologyData  # noqa: E402
from services.ontology_generate_guard import validate_generated_ontology  # noqa: E402


def stage_prompt(stage_id: str) -> str:
    return build_stage_prompt(stage_id, catalog_text="公共函数目录")


ALL_STAGE_PROMPTS = "\n".join(stage_prompt(stage.id) for stage in STAGES)
ALL_ANALYSIS_TEXT = ANALYSIS_STABLE_PROMPT + "\n" + ALL_STAGE_PROMPTS


class TestOntologyPrompt(unittest.TestCase):
    def setUp(self) -> None:
        self.prompt = ONTOLOGY_GENERATE_PROMPT_TEMPLATE.format(
            template_content="TEMPLATE", markdown_content="DOC", allowed_sections="metadata、concepts"
        )

    def test_占位符与运行时入参一致(self) -> None:
        """生成端点只传 template_content / markdown_content / allowed_sections。"""
        self.assertIn("TEMPLATE", self.prompt)
        self.assertIn("DOC", self.prompt)
        self.assertIn("metadata、concepts", self.prompt)

    def test_系统提示词只输出YAML(self) -> None:
        self.assertIn("YAML", ONTOLOGY_GENERATE_SYSTEM_PROMPT)

    def test_不再要求模型抄写metadata(self) -> None:
        """metadata 由服务端落盘时重建，提示词不应再要求逐字段引用来源信息（双重来源）。"""
        self.assertNotIn("【来源信息】", self.prompt)
        for field in ("source_file", "source_thread", "created_at"):
            self.assertNotIn(field, self.prompt)

    def test_创建类与非创建类的from_status口径不矛盾(self) -> None:
        self.assertIn("不涉及生命周期变化的 command", self.prompt)
        self.assertIn("创建类行为 `from_status` 留空字符串", self.prompt)
        self.assertIn("非创建类 command 的 `from_status` 必填", self.prompt)

    def test_规则判断只用函数返回值且不限类型(self) -> None:
        for prompt in (stage_prompt("阶段5B"), VALIDATION_PROMPT_TEMPLATE,
                       self.prompt, RULE_DESIGN_GENERATE_PROMPT):
            self.assertIn("规则只能依据一个或多个关联函数的返回值判断", prompt)
            self.assertIn("不限函数类型", prompt)

    def test_能力问题贯穿归档和验证(self) -> None:
        validation = VALIDATION_PROMPT_TEMPLATE.format(analysis_content="CQ01：哪些订单缺料？")
        for prompt in (stage_prompt("阶段6"), CONTEXT_SUMMARY_SYSTEM_PROMPT, validation):
            self.assertIn("CQ", prompt)
            self.assertIn("编号", prompt)
        for prompt in (stage_prompt("阶段6"), validation):
            self.assertIn("部分覆盖", prompt)
            self.assertIn("未覆盖", prompt)

    @patch("services.ontology_generate_guard.read_common_functions", return_value=[])
    def test_附录示例和无状态写入通过生成校验(self, _catalog) -> None:
        appendix = ANALYSIS_STABLE_PROMPT.split("# 附录：", 1)[1]
        params, records, affected, validation = [
            json.loads(block) for block in re.findall(r"^\{.*?^\}", appendix, re.M | re.S)
        ]
        data = OntologyData(
            concepts=[
                {"name": "RawMaterial", "title": "原材料", "attributes": [
                    {"name": "rawMaterialId", "type": "string", "title": "原材料ID"},
                ]},
                {"name": "PurchaseRecord", "title": "采购记录", "attributes": [
                    {"name": "purchaseRecordId", "type": "string", "title": "采购单号"},
                ]},
            ],
            behaviors=[
                {"name": "UpdateRawMaterial", "op_type": "command", "related_concept": "RawMaterial",
                 "from_status": "", "to_status": "", "params": {"rawMaterialId": params["rawMaterialId"]},
                 "response": affected},
                {"name": "QueryPurchaseRecord", "op_type": "query", "related_concept": "PurchaseRecord",
                 "params": {"purchaseRecordId": {"type": "string", "title": "采购单号", "required": True}},
                 "response": records},
            ],
            functions=[{"name": "checkUnits", "type": "VALIDATION", "related_concepts": ["RawMaterial"],
                        "code_file": "functions/checkUnits.py", "params": params, "response": validation}],
        )
        validate_generated_ontology(data)

    def test_行为名前缀与返回结构口径已写入(self) -> None:
        self.assertIn("Create` / `Add` / `Import` / `Insert` / `New", self.prompt)
        self.assertIn("Update` / `Delete` / `Remove` / `Cancel", self.prompt)

    def test_函数名全局唯一已写入(self) -> None:
        self.assertIn("函数名必须全局唯一", self.prompt)

    def test_需求侧初始状态置首(self) -> None:
        self.assertIn("初始状态（对象创建后的第一个状态）必须排在枚举第一位", stage_prompt("阶段1B"))

    def test_阶段0候选能力问题不含标签列(self) -> None:
        stage0 = stage_prompt("阶段0")
        self.assertIn("表头：编号｜业务问题｜预期答案或验收依据", stage0)
        self.assertNotIn("编号｜业务问题｜标签｜预期答案或验收依据", stage0)
        self.assertNotIn("标签从概念、关系、行为、函数、规则中按需多选", stage0)
        # 引用草稿原始 CQ 时以其为需求基准，不允许随意发散
        self.assertIn("以这些原始 CQ 为需求基准逐条覆盖，不得随意发散、增删或改写问题", stage0)

    def test_不再包含阶段定稿轮与全量回退(self) -> None:
        self.assertNotIn("阶段定稿", ALL_ANALYSIS_TEXT)
        self.assertNotIn("定稿轮", ALL_ANALYSIS_TEXT)
        self.assertNotIn("阶段4［4A+4B］", ALL_ANALYSIS_TEXT)
        # 稳定前缀给出阶段总览与推进口径，不再含任何阶段专属规则
        self.assertIn("# 阶段总览", ANALYSIS_STABLE_PROMPT)
        for stage in STAGES:
            self.assertIn(f"- {stage.id} {stage.name}", ANALYSIS_STABLE_PROMPT)
        self.assertIn("当前阶段由系统给出，不得自行跳到其他阶段", ANALYSIS_STABLE_PROMPT)

    def test_概念关系名称固定格式已写入(self) -> None:
        """概念关系 name = 关系类型小驼峰 + 目标概念（不含源概念，与 2B 对齐）；title 只给关系词。"""
        self.assertIn("equivalentClass{目标概念英文名}", self.prompt)
        self.assertIn("disjointWith{目标概念英文名}", self.prompt)
        self.assertIn("title = `等价` / `互斥`", self.prompt)
        self.assertIn("title 固定 `是一种`", self.prompt)
        self.assertIn("subClassOfBusinessDocument", self.prompt)
        self.assertIn("disjointWithPurchaseOrder", self.prompt)
        self.assertIn("不含源概念", ANALYSIS_STABLE_PROMPT)
        self.assertIn("`subClassOf` / `equivalentClass` / `disjointWith`", stage_prompt("阶段2A"))

    def test_对象关系动词命名与单方向约束已写入(self) -> None:
        """对象关系 name = 动词英文+目标概念（整体小驼峰）；禁止正反各一条（代码不拦）。"""
        self.assertIn("{动词英文}{目标概念英文名}", self.prompt)
        self.assertIn("containsOrderDetail", self.prompt)
        self.assertIn("关系名允许重复", self.prompt)
        self.assertIn("同一对概念只登记一个方向", self.prompt)
        self.assertIn("禁止 有/关联/涉及/使用", self.prompt)
        self.assertIn("同一对概念只登记一个方向", stage_prompt("阶段2B"))
        self.assertIn("containsPurchaseOrderDetail", stage_prompt("阶段2B"))
        self.assertIn("小驼峰（camelCase）", ANALYSIS_STABLE_PROMPT)
        self.assertIn("| 属性名 / 参数名 | 小驼峰 |", ANALYSIS_STABLE_PROMPT)

    def test_共用约束单点组合无残留占位符(self) -> None:
        """方向约定与行为参数口径由 SHARED_RULES 单点定义、组合进阶段与验证提示词。"""
        for prompt in ALL_ANALYSIS_TEXT.split("\n\n") + [VALIDATION_PROMPT_TEMPLATE]:
            self.assertNotIn("{RULE_", prompt)
        self.assertIn(RULE_OBJECT_DIRECTION, stage_prompt("阶段2B"))
        self.assertIn(RULE_OBJECT_DIRECTION, VALIDATION_PROMPT_TEMPLATE)
        self.assertIn(RULE_BEHAVIOR_PARAMS, stage_prompt("阶段3"))
        self.assertIn(RULE_BEHAVIOR_PARAMS, VALIDATION_PROMPT_TEMPLATE)
        self.assertIn(RULE_INHERITANCE_CHAIN, stage_prompt("阶段6"))
        self.assertIn(RULE_INHERITANCE_CHAIN, VALIDATION_PROMPT_TEMPLATE)
        self.assertIn(RULE_CQ_COVERAGE, stage_prompt("阶段6"))
        self.assertIn(RULE_CQ_COVERAGE, VALIDATION_PROMPT_TEMPLATE)
        # 阶段专属规则不得复制进稳定前缀或其他阶段
        self.assertNotIn(RULE_OBJECT_DIRECTION, ANALYSIS_STABLE_PROMPT)
        self.assertNotIn(RULE_OBJECT_DIRECTION, stage_prompt("阶段1B"))
        self.assertIn("单值端指向多值端", RULE_OBJECT_DIRECTION)
        self.assertIn("主体/整体/拥有者/父级/上游", RULE_OBJECT_DIRECTION)
        self.assertIn("禁止同一事实正反重复登记", RULE_OBJECT_DIRECTION)
        self.assertIn("禁止编造概念中不存在的参数名", RULE_BEHAVIOR_PARAMS)
        self.assertIn("query 不强制必填参数", RULE_BEHAVIOR_PARAMS)
        self.assertIn("单父、是否成环", RULE_INHERITANCE_CHAIN)
        self.assertIn("部分覆盖、未覆盖", RULE_CQ_COVERAGE)

    def test_对象关系方向约定已写入(self) -> None:
        """对象关系方向：阶段2B 主讲、阶段6 检查与验证模板共用同一片段。"""
        stage2b = stage_prompt("阶段2B")
        self.assertIn("**方向约定（强制）**", stage2b)
        self.assertIn("统一从单值端指向多值端", stage2b)
        self.assertIn("方向是否符合方向约定", stage2b)
        self.assertIn("对象关系方向检查", stage_prompt("阶段6"))
        self.assertIn("对象关系方向须符合约定", VALIDATION_PROMPT_TEMPLATE)

    def test_候选连接键在阶段1B前置确认(self) -> None:
        """阶段1B 确认候选连接键，阶段2B 直接选用，避免回退返工。"""
        self.assertIn("同时确认「候选连接键」", stage_prompt("阶段1B"))
        self.assertIn("优先从阶段1B已确认的「候选连接键」中选用", stage_prompt("阶段2B"))

    def test_基数格式与函数性推导已写入(self) -> None:
        """基数采用 min..max : min..max，函数性按上界（max=1）推导。"""
        stage2b = stage_prompt("阶段2B")
        for prompt in (stage2b, self.prompt):
            self.assertIn("`{源端 min}..{max} : {目标端 min}..{max}`", prompt)
            self.assertIn("1..1 : 1..*", prompt)
            self.assertIn("1..* : 1..*", prompt)
        self.assertIn("目标端 max=1 ⇒ Functional", stage2b)
        self.assertIn("源端 max=1 ⇒ InverseFunctional", stage2b)
        self.assertIn("目标端 max=1 对应 Functional", VALIDATION_PROMPT_TEMPLATE)
        self.assertIn("源端 max=1 对应 InverseFunctional", VALIDATION_PROMPT_TEMPLATE)

    def test_基数语义与OWL区别已写入(self) -> None:
        """基数语义边界：ER/UML 两端多重性标注，不等同于 OWL cardinality restriction。"""
        for prompt in (stage_prompt("阶段2B"), self.prompt):
            self.assertIn("不等同于 OWL 的 cardinality restriction", prompt)
            self.assertIn("Functional / InverseFunctional 只", prompt)
            self.assertIn("至多 1", prompt)

    def test_行为参数必须取自概念属性且query不强制必填(self) -> None:
        """query 与 command 同一口径：行为 params 必须取自概念有效属性；query 允许全选填。"""
        stage3 = stage_prompt("阶段3")
        self.assertNotIn("至少有一个必填参数", ALL_ANALYSIS_TEXT)
        self.assertNotIn("至少有一个必填参数", VALIDATION_PROMPT_TEMPLATE)
        self.assertIn("无论 query 还是 command", RULE_BEHAVIOR_PARAMS)
        self.assertIn("禁止编造概念中不存在的参数名", RULE_BEHAVIOR_PARAMS)
        self.assertIn("query 不强制必填参数", RULE_BEHAVIOR_PARAMS)
        self.assertIn("严格取自关联概念的有效属性英文名", stage3)
        self.assertIn("rawMaterialSet", ANALYSIS_STABLE_PROMPT)


if __name__ == "__main__":
    unittest.main()
