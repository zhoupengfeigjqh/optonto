"""需求分析系统提示词的运行期拼装（阶段分片 + 公共函数清单注入阶段4A）。

覆盖以下契约：
- 阶段4A 片段保留 ``{common_functions_catalog}`` 占位符（否则清单永远进不去），且仅阶段4A 注入；
- 拼装后注入名称、描述和精简签名，区分固定字段、动态返回和无参数；
- 平台未配置公共函数时降级为固定提示文案，不留下空段或占位符；
- 阶段切换后系统提示词切到对应阶段片段且不混入其他阶段。

公共函数清单全部打桩，不读真实 ``.data``（章程 III：外部数据必须打桩）。
运行：
    cd core-backend && python -m pytest tests/test_chat_system_prompt.py -q
"""

import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from prompts.analysis import ANALYSIS_STABLE_PROMPT  # noqa: E402
from prompts.stages import get_stage  # noqa: E402
from routers.chat import _langchain_stream  # noqa: E402
from services import stage_prompt, stage_state  # noqa: E402
from services.context_compactor import build_view  # noqa: E402
from services.function_catalog import common_functions_catalog_text  # noqa: E402

COMMON_FUNCTIONS = [
    {"name": "aggregateData", "title": "聚合汇总", "description": "按分组字段对数值列求和/计数。"},
    {"name": "joinData", "title": "数据关联", "description": "按同名字段关联左右两个记录集。"},
]

PLACEHOLDER = "{common_functions_catalog}"


def state_at(stage_id: str) -> dict:
    return {**stage_state.initial_state(), "current_stage": stage_id}


def system_message(stage_id: str, **kwargs) -> str:
    """按阶段取系统提示词（与运行期同一入口 services.stage_prompt）。"""
    return stage_prompt.build_system_prompt({"stage_state": state_at(stage_id)}, **kwargs)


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
            prompt = system_message("阶段4A")
        self.assertIn("rows: array<object> 必填 记录", prompt)
        self.assertIn("rows[].qty: integer 必填 数量", prompt)
        self.assertIn('mode: string 选填 ["sum","avg"]', prompt)
        self.assertIn("groups[].value: number 统计值", prompt)
        self.assertNotIn("9999", prompt)
        self.assertNotIn("private.py", prompt)
        self.assertNotIn(PLACEHOLDER, prompt)

    def test_模板保留公共函数占位符(self) -> None:
        self.assertIn(PLACEHOLDER, get_stage("阶段4A").prompt)
        self.assertNotIn(PLACEHOLDER, ANALYSIS_STABLE_PROMPT)

    def test_拼装后注入清单且无残留占位符(self) -> None:
        catalog = "- aggregateData（聚合汇总）：按分组字段对数值列求和/计数。"
        with mock.patch("services.function_catalog.common_functions_catalog_text", return_value=catalog):
            prompt = system_message("阶段4A")
        self.assertIn(catalog, prompt)
        self.assertNotIn(PLACEHOLDER, prompt)
        self.assertNotIn("{business_info}", prompt)

    def test_其他阶段不注入公共函数目录(self) -> None:
        catalog = "- aggregateData（聚合汇总）：按分组字段对数值列求和/计数。"
        with mock.patch("services.function_catalog.common_functions_catalog_text",
                        return_value=catalog) as patched:
            prompt = system_message("阶段1B")
        patched.assert_not_called()
        self.assertNotIn(catalog, prompt)

    def test_拼装后允许仅依据公共函数返回值判断(self) -> None:
        prompt = system_message("阶段5B")
        self.assertIn("可仅用公共函数", prompt)
        self.assertNotIn("不能充当规则的判断函数", prompt)

    def test_阶段切换后系统提示词切换且不混入其他阶段(self) -> None:
        p1b = system_message("阶段1B")
        p4b = system_message("阶段4B")
        self.assertIn("## 当前阶段任务：阶段1B 属性确认", p1b)
        self.assertIn("## 当前阶段任务：阶段4B 函数确认", p4b)
        self.assertNotIn("## 当前阶段任务：阶段4B", p1b)
        self.assertNotIn("## 当前阶段任务：阶段1B", p4b)
        self.assertIn("- 当前阶段：阶段1B · 属性确认", p1b)
        self.assertIn("- 当前阶段：阶段4B · 函数确认", p4b)
        self.assertIn("同名属性跨概念比对表", p1b)
        self.assertNotIn("同名属性跨概念比对表", p4b)
        self.assertIn("双重用途自检", p4b)
        self.assertNotIn("双重用途自检", p1b)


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
            system_content = system_message(
                "阶段0", grilling=True, summary_text=summary,
                ontology_refs_text="存量参考快照",
            )
            async for _ in _langchain_stream(llm, view, system_content=system_content):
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
