"""本体生成 / 需求分析提示词的「可格式化 + 关键口径」回归测试。

提示词是纯文本资产，最容易被改坏且没有编译期保护：占位符不匹配会让生成端点直接 500，
口径冲突（如 from_status 空串）会让模型产出被保存期校验拒绝的 YAML。这里锁住几条关键约束。

运行：
    cd core-backend && python -m pytest tests/test_ontology_prompt.py -q
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from prompts.analysis import ANALYSIS_SYSTEM_PROMPT  # noqa: E402
from prompts.ontology_generate import (  # noqa: E402
    ONTOLOGY_GENERATE_PROMPT_TEMPLATE,
    ONTOLOGY_GENERATE_SYSTEM_PROMPT,
)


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
        self.assertIn("创建类行为 `from_status` 留空字符串", self.prompt)
        self.assertIn("非创建类 command 的 `from_status` 必填", self.prompt)

    def test_行为名前缀与返回结构口径已写入(self) -> None:
        self.assertIn("Create` / `Add` / `Import` / `Insert` / `New", self.prompt)
        self.assertIn("Update` / `Delete` / `Remove` / `Cancel", self.prompt)

    def test_函数名全局唯一已写入(self) -> None:
        self.assertIn("函数名必须全局唯一", self.prompt)

    def test_需求侧初始状态置首(self) -> None:
        self.assertIn("初始状态（对象创建后的第一个状态）必须排在枚举第一位", ANALYSIS_SYSTEM_PROMPT)

    def test_概念关系名称固定格式已写入(self) -> None:
        """概念关系 name 含两端概念名（否则合并按 name 去重会静默丢行）；title 只给关系词。"""
        self.assertIn("EquivalentClass{目标概念英文名}", self.prompt)
        self.assertIn("title = `等价` / `互斥`", self.prompt)
        self.assertIn("title 固定 `是一种`", self.prompt)

    def test_对象关系动词命名与单方向约束已写入(self) -> None:
        """对象关系 name = 源+动词英文+目标；title 只填动词；禁止正反各一条（代码不拦）。"""
        self.assertIn("{动词英文}{目标概念英文名}", self.prompt)
        self.assertIn("关系名允许重复", self.prompt)
        self.assertIn("同一对概念只登记一个方向", self.prompt)
        self.assertIn("禁止 有/关联/涉及/使用", self.prompt)
        self.assertIn("同一对概念只登记一个方向", ANALYSIS_SYSTEM_PROMPT)


if __name__ == "__main__":
    unittest.main()
