"""对话生成链路的错误语义契约（章程 VI：错误码要有区分度）。

覆盖 ``/api/threads/{id}/generate-ontology`` 与 ``/api/threads/{id}/validate`` 两类失败：

- 未配置 LLM（部署缺配置）→ **503**（``errors.NotConfiguredError``），不是 400 也不是 500；
- 入参缺失 → **400**，且不得被兜底 ``except Exception`` 包成 500；
- 两类失败都**不落盘**（不产出 ``*.yaml``、不改线程状态）。

线程目录指向临时目录、模板与 LLM 全部打桩，不触碰真实 ``.data``、不联网。

运行：
    cd core-backend && python -m pytest tests/test_chat_generate_api.py -q
"""

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient  # noqa: E402

from main import app  # noqa: E402
from services import thread_store  # noqa: E402

BASE = "/api/threads"
REQ_NAME = "requirement.md"


class _FakeLLM:
    """只回一段固定文本的假模型（避免联网，也不消耗真实额度）。"""

    def __init__(self, content: str) -> None:
        self.content = content

    async def ainvoke(self, messages):  # noqa: D401 - 与 langchain 接口同名
        class _Response:
            content = self.content

        return _Response()


class ChatGenerateCase(unittest.TestCase):
    """统一夹具：线程落在临时目录，模板与身份解析打桩。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

        for patcher in (
            mock.patch("services.thread_store.DEMAND_THREADS_DIR", self.root),
            mock.patch("services.thread_store.resolve_ids", return_value=("1", "2")),
            mock.patch("services.thread_store.read_template_text", return_value=""),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

        self.client = TestClient(app, raise_server_exceptions=False)
        self.thread = thread_store.create_thread(
            title="新对话",
            scenario_name="订单场景",
            ontology_name="订单排程",
            version="1.0",
        )
        self.tid = self.thread["id"]
        thread_store.write_requirement_md(self.tid, REQ_NAME, "# 需求\n\n下单流程。\n")

    def thread_file(self, name: str) -> Path:
        return thread_store.thread_dir(self.tid) / name

    # ─── 未配置 LLM：503 ────────────────────────────────────────────────────

    def test_generate_ontology_without_llm_key_is_503(self):
        with mock.patch("routers.chat.build_llm", return_value=None):
            r = self.client.post(f"{BASE}/{self.tid}/generate-ontology", json={"filename": REQ_NAME})
        self.assertEqual(r.status_code, 503, r.text)
        body = r.json()
        self.assertEqual(body["code"], 503)
        self.assertIn("未配置 LLM API Key", body["message"])
        # 失败不落盘、不改状态
        self.assertFalse(self.thread_file("requirement.yaml").exists())
        self.assertNotEqual(thread_store.load_thread(self.tid)[0].get("status"), "documented")

    def test_validate_without_llm_key_is_503(self):
        thread_store.append_messages(self.tid, [{"role": "assistant", "content": "分析结论：一致"}])
        with mock.patch("routers.chat.build_llm", return_value=None):
            r = self.client.post(f"{BASE}/{self.tid}/validate", json={"selected_indices": [0]})
        self.assertEqual(r.status_code, 503, r.text)
        self.assertIn("未配置 LLM API Key", r.json()["message"])
        self.assertNotIn("validate_result", thread_store.load_thread(self.tid)[0])

    # ─── 业务异常不被兜底吞成 500 ───────────────────────────────────────────

    def test_generate_ontology_missing_filename_is_400(self):
        with mock.patch("routers.chat.build_llm", return_value=None):
            r = self.client.post(f"{BASE}/{self.tid}/generate-ontology", json={})
        self.assertEqual(r.status_code, 400, r.text)
        self.assertEqual(r.json()["message"], "请提供需求文件名")

    def test_validate_without_selection_is_400(self):
        r = self.client.post(f"{BASE}/{self.tid}/validate", json={"selected_indices": []})
        self.assertEqual(r.status_code, 400, r.text)
        self.assertEqual(r.json()["message"], "请先选择要验证的助手回复内容")

    # ─── 生成结果语义校验闸（提示词违规不得落盘） ────────────────────────────

    def test_generate_ontology_语义违规被拦截且不落盘(self):
        """模型输出被 Pydantic 接受（结构合法）但语义违规（关联概念不存在）→ 400。"""
        bad_yaml = (
            "metadata: {}\n"
            "concepts:\n"
            "- name: Order\n"
            "  title: 订单\n"
            "  attributes:\n"
            "  - name: orderId\n"
            "    type: string\n"
            "    title: 订单编号\n"
            "behaviors:\n"
            "- name: CreateOrder\n"
            "  title: 创建订单\n"
            "  op_type: command\n"
            "  concept: MissingConcept\n"
            "  params: {}\n"
            "  response:\n"
            "    result:\n"
            "      type: array\n"
            "      title: 新建的订单\n"
            "      items:\n"
            "        type: object\n"
            "        properties:\n"
            "          orderId:\n"
            "            type: string\n"
            "            title: 订单编号\n"
        )
        with mock.patch("routers.chat.build_llm", return_value=_FakeLLM(bad_yaml)):
            r = self.client.post(f"{BASE}/{self.tid}/generate-ontology", json={"filename": REQ_NAME})
        self.assertEqual(r.status_code, 400, r.text)
        self.assertIn("语义校验", r.json()["message"])
        self.assertIn("关联概念不存在", r.json()["message"])
        self.assertFalse(self.thread_file("requirement.yaml").exists())

    def test_关系分片可引用同版本已生成的概念分片(self):
        """单篇「关系汇总」生成时，源/目标概念与属性允许来自同版本概念分片。"""
        thread_store.write_requirement_md(self.tid, "concept.md", "# 概念\n")
        thread_store.write_generated_yaml(self.tid, "concept.yaml", {
            "metadata": {"source_file": "concept.md"},
            "concepts": [
                {"name": "Order", "title": "订单", "attributes": [
                    {"name": "orderId", "type": "string", "title": "订单编号"}]},
                {"name": "OrderLine", "title": "订单行", "attributes": [
                    {"name": "lineId", "type": "string", "title": "行编号"},
                    {"name": "orderId", "type": "string", "title": "订单编号"}]},
            ],
        })
        relation_yaml = (
            "metadata: {}\n"
            "object_relations:\n"
            "- name: HasLine\n"
            "  title: 包含订单行\n"
            "  source: Order\n"
            "  target: OrderLine\n"
            "  cardinality: '1..1 : 1..*'\n"
            "  relation_type:\n"
            "  - InverseFunctional\n"
            "  source_attr: orderId\n"
            "  target_attr: orderId\n"
        )
        with mock.patch("routers.chat.build_llm", return_value=_FakeLLM(relation_yaml)):
            r = self.client.post(f"{BASE}/{self.tid}/generate-ontology", json={"filename": REQ_NAME})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["stats"]["object_relations"], 1)
        self.assertTrue(self.thread_file("requirement.yaml").exists())

    def test_关系分片缺少概念分片时仍拦截且不落盘(self):
        relation_yaml = (
            "metadata: {}\n"
            "object_relations:\n"
            "- name: HasLine\n"
            "  title: 包含订单行\n"
            "  source: Order\n"
            "  target: OrderLine\n"
            "  cardinality: '1..1 : 1..*'\n"
            "  relation_type:\n"
            "  - InverseFunctional\n"
            "  source_attr: orderId\n"
            "  target_attr: orderId\n"
        )
        with mock.patch("routers.chat.build_llm", return_value=_FakeLLM(relation_yaml)):
            r = self.client.post(f"{BASE}/{self.tid}/generate-ontology", json={"filename": REQ_NAME})
        self.assertEqual(r.status_code, 400, r.text)
        self.assertIn("源概念不存在", r.json()["message"])
        self.assertFalse(self.thread_file("requirement.yaml").exists())


if __name__ == "__main__":
    unittest.main()
