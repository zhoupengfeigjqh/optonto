"""需求分析系统提示词的运行期拼装（公共函数清单注入阶段4A）。

覆盖三条契约：

- 提示词模板保留 ``{common_functions_catalog}`` 占位符（否则清单永远进不去）；
- 拼装后占位符被替换为「名称（中文名）：描述」清单，且不留残留占位符；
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
from routers.chat import _build_system_message  # noqa: E402
from services.function_catalog import common_functions_catalog_text  # noqa: E402

COMMON_FUNCTIONS = [
    {"name": "aggregateData", "title": "聚合汇总", "description": "按分组字段对数值列求和/计数。"},
    {"name": "joinData", "title": "数据关联", "description": "按同名字段关联左右两个记录集。"},
]

PLACEHOLDER = "{common_functions_catalog}"


class CommonFunctionsCatalogTextTest(unittest.TestCase):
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
    def test_模板保留公共函数占位符(self) -> None:
        self.assertIn(PLACEHOLDER, ANALYSIS_SYSTEM_PROMPT)

    def test_拼装后注入清单且无残留占位符(self) -> None:
        catalog = "- aggregateData（聚合汇总）：按分组字段对数值列求和/计数。"
        with mock.patch("routers.chat.common_functions_catalog_text", return_value=catalog):
            prompt = _build_system_message("某制造企业的订单排程需求")
        self.assertIn(catalog, prompt)
        self.assertNotIn(PLACEHOLDER, prompt)
        # 业务基线替换不受影响
        self.assertIn("某制造企业的订单排程需求", prompt)

    def test_拼装后仍声明公共函数不能充当判断函数(self) -> None:
        with mock.patch("routers.chat.common_functions_catalog_text", return_value="- x"):
            prompt = _build_system_message("业务背景")
        self.assertIn("不能充当规则的判断函数", prompt)


if __name__ == "__main__":
    unittest.main()
