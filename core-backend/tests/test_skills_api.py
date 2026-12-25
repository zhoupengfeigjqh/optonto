"""技能生成端点集成测试（fastapi.testclient）。

覆盖（spec 014 FR-013/FR-014 + tasks T011）：
- 响应契约仍为 ``{message, skill_name, content}``，正文含三个二级章节；
- **不调用 LLM**：路由模块不得再持有 ``llm_text``/提示词，生成结果与纯函数渲染逐字相同；
- 未配置 ``LLM_API_KEY`` 也能生成（不再有 400/503）；
- ``skill_name`` 非法仍 400、本体不存在仍 404；
- 头部 ``metadata`` 四元组仍由服务端注入，用户填的简介覆盖渲染默认值。

全部打桩：本体命名、本体数据、注册表、落盘；不触碰真实 ``.data``。
单条命令：``cd core-backend && python -m unittest tests.test_skills_api -v``
"""

import sys
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient  # noqa: E402

from errors import NotFoundError  # noqa: E402
from main import app  # noqa: E402
from routers import skills as skills_router  # noqa: E402
from schemas import (  # noqa: E402
    AttributeItem,
    ConceptItem,
    OntologyData,
    ObjectRelationItem,
)
from services import skill_render, skill_store  # noqa: E402

SKILL_NAME = "raw-material-inventory"
URL = f"/api/ontologies/1/skills/{SKILL_NAME}/generate"


def _data() -> OntologyData:
    """2 概念（其一有属性）、1 条对象关系。"""
    return OntologyData(
        concepts=[
            ConceptItem(
                name="RawMaterial", title="原材料", description="原材料主数据",
                attributes=[AttributeItem(name="unit", title="单位", type="string")],
            ),
            ConceptItem(name="PurchaseRecord", title="采购记录", description="采购记录"),
        ],
        object_relations=[
            ObjectRelationItem(name="RecordsRawMaterial", title="记录原材料",
                         source="PurchaseRecord", target="RawMaterial", cardinality="1..* : 1..1"),
        ],
    )


class GenerateSkillApiCase(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)
        self.written: list[tuple] = []
        patches = [
            patch.object(skills_router, "get_ontology_names",
                         new=AsyncMock(return_value=("生产调度", "原材料采购"))),
            patch.object(skills_router, "load_ontology_data", return_value=_data()),
            patch.object(skills_router.ontology_registry, "scenario_by_name", return_value=None),
            patch.object(skill_store, "write_skill_md",
                         side_effect=lambda *a, **kw: self.written.append(a)),
        ]
        for item in patches:
            item.start()
            self.addCleanup(item.stop)

    def test_response_contract_and_three_sections(self):
        response = self.client.post(URL, json={"description": ""})
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(set(body), {"message", "skill_name", "content"})
        self.assertEqual(body["skill_name"], SKILL_NAME)
        sections = [line for line in body["content"].splitlines() if line.startswith("## ")]
        self.assertEqual(sections, list(skill_render.SECTION_TITLES))
        for absent in ("行为定义", "函数定义", "规则定义", "重要业务流程", "五元组"):
            self.assertNotIn(absent, body["content"])

    def test_generated_body_equals_pure_render(self):
        """落盘前只注入 metadata（改 frontmatter），`---` 之后的正文必须与纯函数逐字相同。"""
        body = self.client.post(URL, json={"description": ""}).json()
        expected = skill_render.render_skill(
            _data(), skill_name=SKILL_NAME, description="",
            ontology_name="原材料采购", scenario_name="生产调度",
        )
        expected_body = expected.split("\n---\n", 1)[1]
        self.assertTrue(body["content"].endswith(expected_body))

    def test_no_llm_dependency_in_router(self):
        """改造后路由模块不得再持有模型/提示词入口（防止有人把 LLM 分支加回来）。"""
        for name in ("llm_text", "load_env", "SKILL_GENERATE_PROMPT", "ontology_summary"):
            self.assertFalse(hasattr(skills_router, name), f"routers.skills 仍持有 {name}")

    def test_generate_without_llm_api_key_succeeds(self):
        with patch.dict("os.environ", {"LLM_API_KEY": ""}, clear=False):
            self.assertEqual(self.client.post(URL, json={}).status_code, 200)

    def test_metadata_injected_and_description_override(self):
        content = self.client.post(URL, json={"description": "我自己的简介：含冒号"}).json()["content"]
        head = content.split("\n---", 1)[0]
        self.assertIn("metadata:", head)
        self.assertIn("我自己的简介：含冒号", head)          # 用户填的简介覆盖渲染默认值
        self.assertIn("ontology_id", head)
        self.assertIn("原材料采购", head)
        self.assertIn("生产调度", head)
        self.assertEqual(len(self.written), 1)

    def test_invalid_skill_name_still_400(self):
        response = self.client.post("/api/ontologies/1/skills/Bad_Name/generate", json={})
        self.assertEqual(response.status_code, 400)

    def test_missing_ontology_still_404(self):
        with patch.object(skills_router, "get_ontology_names",
                          new=AsyncMock(side_effect=NotFoundError("本体不存在"))):
            self.assertEqual(self.client.post(URL, json={}).status_code, 404)


if __name__ == "__main__":
    unittest.main()
