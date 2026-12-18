"""需求分析系统提示词的运行期拼装（公共函数清单注入阶段4A）。

覆盖以下契约：

- 提示词模板保留 ``{common_functions_catalog}`` 占位符（否则清单永远进不去）；
- 拼装后注入名称、描述和精简签名，区分固定字段、动态返回和无参数；
- 平台未配置公共函数时降级为固定提示文案，不留下空段或占位符。

公共函数清单全部打桩，不读真实 ``.data``（章程 III：外部数据必须打桩）。
运行：
    cd core-backend && python -m pytest tests/test_chat_system_prompt.py -q
"""

import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from prompts.analysis import ANALYSIS_SYSTEM_PROMPT  # noqa: E402
from routers.chat import _build_system_message, _langchain_stream  # noqa: E402
from services.context_compactor import build_view  # noqa: E402
from services.function_catalog import common_functions_catalog_text  # noqa: E402

COMMON_FUNCTIONS = [
    {"name": "aggregateData", "title": "聚合汇总", "description": "按分组字段对数值列求和/计数。"},
    {"name": "joinData", "title": "数据关联", "description": "按同名字段关联左右两个记录集。"},
]

PLACEHOLDER = "{common_functions_catalog}"


class CommonFunctionsCatalogTextTest(unittest.TestCase):
    def test_无参数和动态返回不伪造字段(self) -> None:
        functions = [
            {"name": "today", "inputSchema": {"type": "object", "properties": {}}},
            {"name": "aggregateData", "response": {"type": "object", "title": "聚合结果"}},
        ]
        with mock.patch("services.function_catalog.read_common_functions", return_value=functions):
            text = common_functions_catalog_text()
        self.assertIn("输入：无参数", text)
        self.assertIn("返回：object（未声明固定字段）", text)
        self.assertNotIn("total", text)

    def test_清单文本为名称_中文名_描述(self) -> None:
        with mock.patch("services.function_catalog.read_common_functions",
                        return_value=COMMON_FUNCTIONS):
            text = common_functions_catalog_text()
        self.assertIn("- aggregateData（聚合汇总）：按分组字段对数值列求和/计数。", text)
        self.assertIn("- joinData（数据关联）：按同名字段关联左右两个记录集。", text)

    def test_缺少中文名或描述时降级不报错(self) -> None:
        with mock.patch("services.function_catalog.read_common_functions",
                        return_value=[{"name": "maxValue"}]):
            text = common_functions_catalog_text()
        self.assertIn("maxValue（maxValue）：无描述", text)

    def test_未配置公共函数时给出明确文案(self) -> None:
        with mock.patch("services.function_catalog.read_common_functions", return_value=[]):
            text = common_functions_catalog_text()
        self.assertEqual(text, "（当前平台未配置公共函数）")


class AnalysisPromptAssemblyTest(unittest.TestCase):
    def test_注入精简签名并保留嵌套字段的必填范围(self) -> None:
        fn = {
            "name": "summarize", "code_file": "private.py",
            "inputSchema": {
                "type": "object", "required": ["rows"],
                "properties": {
                    "rows": {"type": "array", "title": "记录", "items": {
                        "type": "object", "required": ["qty"],
                        "properties": {"qty": {"type": "integer", "title": "数量", "example": 9999}},
                    }},
                    "mode": {"type": "string", "enum": ["sum", "avg"]},
                },
            },
            "response": {"type": "object", "properties": {
                "groups": {"type": "array", "items": {"type": "object", "properties": {
                    "value": {"type": "number", "title": "统计值"},
                }}},
            }},
        }
        with mock.patch("services.function_catalog.read_common_functions", return_value=[fn]):
            prompt = _build_system_message()
        self.assertIn("rows: array<object> 必填 记录", prompt)
        self.assertIn("rows[].qty: integer 必填 数量", prompt)
        self.assertIn('mode: string 选填 ["sum","avg"]', prompt)
        self.assertIn("groups[].value: number 统计值", prompt)
        self.assertNotIn("9999", prompt)
        self.assertNotIn("private.py", prompt)
        self.assertNotIn(PLACEHOLDER, prompt)

    def test_模板保留公共函数占位符(self) -> None:
        self.assertIn(PLACEHOLDER, ANALYSIS_SYSTEM_PROMPT)

    def test_拼装后注入清单且无残留占位符(self) -> None:
        catalog = "- aggregateData（聚合汇总）：按分组字段对数值列求和/计数。"
        with mock.patch("routers.chat.common_functions_catalog_text", return_value=catalog):
            prompt = _build_system_message()
        self.assertIn(catalog, prompt)
        self.assertNotIn(PLACEHOLDER, prompt)
        self.assertNotIn("{business_info}", prompt)

    def test_拼装后允许仅依据公共函数返回值判断(self) -> None:
        with mock.patch("routers.chat.common_functions_catalog_text", return_value="- x"):
            prompt = _build_system_message()
        self.assertIn("可仅用公共函数", prompt)
        self.assertNotIn("不能充当规则的判断函数", prompt)


class ChatMessageRolesTest(unittest.IsolatedAsyncioTestCase):
    async def test_首问只走普通用户消息且归档后不补回(self):
        first = "首问原文{common_functions_catalog}"
        thread = {"messages": [
            {"role": "user", "content": first},
            {"role": "assistant", "content": "已讨论"},
            {"role": "user", "content": "继续"},
        ]}
        llm = mock.MagicMock()
        llm.astream.return_value.__aiter__.return_value = []
        for covered in (0, 2):
            thread["context"] = {"covered_until": covered, "summary": "仅采购场景" if covered else ""}
            view, summary = build_view(thread)
            with mock.patch("routers.chat.common_functions_catalog_text", return_value="公共能力"):
                async for _ in _langchain_stream(llm, view, grilling=True, summary_text=summary,
                                                ontology_refs_text="存量参考快照"):
                    pass
            system, *messages = llm.astream.call_args.args[0]
            self.assertNotIn(first, system.content)
            self.assertIn("存量参考快照", system.content)
            self.assertEqual([m.content for m in messages], [first, "已讨论", "继续"][covered:])
            self.assertEqual(messages[0].type, "human")
            if covered:
                self.assertIn(summary, system.content)


if __name__ == "__main__":
    unittest.main()
