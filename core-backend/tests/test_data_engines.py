"""数据引擎端点集成测试（fastapi.testclient，章程 III 强制端点覆盖）。

覆盖 ``/api/ontologies/{id}/data-engines`` 的 **正常、异常、边界**：

- list / create / update / delete（含重名 400、不存在 404）；
- ``POST /{engine}/analyze-mapping``（成功、无 LLM Key 503、LLM 返回不可解析的 200 软失败、
  字段清单外的映射被清洗并入 issues、引擎/行为不存在 404）；
- ``POST /{engine}/call``（转发目标与参数原样透传）。

本体数据、LLM、执行器转发全部打桩，不读写真实 ``.data``。
单条命令复现：
    cd core-backend && python -m unittest tests.test_data_engines -v
"""

import asyncio
import sys
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient  # noqa: E402

from main import app  # noqa: E402
from routers import data_engines as router_module  # noqa: E402
from schemas import BehaviorItem, DataEngineItem, OntologyData  # noqa: E402
from services import runtime_forward, engine_bindings  # noqa: E402

BASE = "/api/ontologies/1/data-engines"


class EngineApiCase(unittest.TestCase):
    """公共夹具：本体数据打桩 + LLM/转发打桩。"""

    def setUp(self):
        self.data = OntologyData(
            behaviors=[BehaviorItem(name="createOrder", title="创建订单")],
            data_engines=[
                DataEngineItem(
                    name="order_engine", title="创建订单", behavior_name="createOrder",
                    input_mapping={"orderNo": "order_no"},
                ),
            ],
        )
        self.load = MagicMock(return_value=self.data)
        self.save = MagicMock()
        patches = [
            patch.object(router_module, "get_ontology_names", new=AsyncMock(return_value=("场景A", "本体A"))),
            patch.object(router_module, "load_ontology_data", new=self.load),
            patch.object(engine_bindings, "load_ontology_data", new=self.load),
            patch.object(engine_bindings, "save_ontology_data", new=self.save),
        ]
        for item in patches:
            item.start()
            self.addCleanup(item.stop)
        self.client = TestClient(app, raise_server_exceptions=False)

    def payload(self, **over) -> dict:
        data = {
            "name": "new_engine", "title": "新引擎", "behavior_name": "createOrder",
            "target": {"server_url": "http://business-mcp:8003/mcp", "tool_name": "create_order"},
            "input_mapping": {}, "output_mapping": {},
        }
        data.update(over)
        return data

    # ─── CRUD ──────────────────────────────────────────────────────────────────

    def test_list_returns_saved_engines(self):
        r = self.client.get(BASE)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual([item["name"] for item in r.json()], ["order_engine"])

    def test_list_empty_ontology(self):
        self.data.data_engines.clear()
        self.assertEqual(self.client.get(BASE).json(), [])

    def test_duplicate_behavior_is_rejected_without_writing(self):
        r = self.client.post(BASE, json=self.payload())
        self.assertEqual(r.status_code, 400)
        self.assertIn("order_engine", r.json()["message"])
        self.save.assert_not_called()

    def test_create_appends_and_saves(self):
        self.data.behaviors.append(BehaviorItem(name="readOrder"))
        r = self.client.post(BASE, json=self.payload(behavior_name="readOrder"))
        self.assertEqual(r.status_code, 201, r.text)
        self.assertEqual(r.json()["name"], "new_engine")
        self.assertEqual([item.name for item in self.data.data_engines], ["order_engine", "new_engine"])
        self.save.assert_called_once()

    def test_create_duplicate_name_conflicts(self):
        r = self.client.post(BASE, json=self.payload(name="order_engine"))
        self.assertEqual(r.status_code, 400, r.text)
        self.save.assert_not_called()

    def test_create_requires_name_and_behavior(self):
        missing_name = self.payload()
        missing_name.pop("name")
        self.assertEqual(self.client.post(BASE, json=missing_name).status_code, 422)
        missing_behavior = self.payload()
        missing_behavior.pop("behavior_name")
        self.assertEqual(self.client.post(BASE, json=missing_behavior).status_code, 422)

    def test_update_replaces_engine(self):
        r = self.client.put(f"{BASE}/order_engine", json=self.payload(name="order_engine", title="改名"))
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(self.data.data_engines[0].title, "改名")
        self.save.assert_called_once()

    def test_update_unknown_engine_404(self):
        r = self.client.put(f"{BASE}/ghost", json=self.payload())
        self.assertEqual(r.status_code, 404, r.text)

    def test_delete_removes_engine(self):
        r = self.client.delete(f"{BASE}/order_engine")
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(self.data.data_engines, [])
        self.save.assert_called_once()

    def test_delete_unknown_engine_404(self):
        r = self.client.delete(f"{BASE}/ghost")
        self.assertEqual(r.status_code, 404, r.text)
        self.save.assert_not_called()

    def test_legacy_target_note_fields_are_ignored(self):
        """存量 YAML 里可能还留着 data_source_name/api_name：读入忽略、响应不再回吐。"""
        self.data.data_engines.clear()
        r = self.client.post(BASE, json=self.payload(
            name="legacy", target={"data_source_name": "业务库", "api_name": "create_order",
                                  "tool_name": "create_order"}))
        self.assertEqual(r.status_code, 201, r.text)
        target = r.json()["target"]
        self.assertNotIn("data_source_name", target)
        self.assertNotIn("api_name", target)
        self.assertEqual(target["tool_name"], "create_order")

    # ─── 智能映射 ──────────────────────────────────────────────────────────────

    def llm_patch(self, result, stripped=None):
        mock = AsyncMock(return_value=(result, stripped))
        return patch.object(router_module, "llm_json", new=mock)

    def test_failed_or_incomplete_analysis_preserves_mappings(self):
        for result in ({"status": "error"}, {"status": "ok", "input_mapping": {}},
                       {"status": "ok", "input_mapping": {"x": []}, "output_mapping": {}},
                       {"status": "ok", "input_mapping": {}, "output_mapping": {},
                        "issues": [{"not": "string"}]}):
            with self.llm_patch(result):
                r = self.client.post(f"{BASE}/order_engine/analyze-mapping")
            self.assertEqual(r.json()["status"], "error")
            self.assertEqual(self.data.data_engines[0].input_mapping, {"orderNo": "order_no"})
        self.save.assert_not_called()

    def test_concurrent_manual_mapping_wins(self):
        latest = self.data.model_copy(deep=True)
        latest.data_engines[0].input_mapping = {"orderNo": "manual"}
        self.load.side_effect = [self.data, latest]
        with self.llm_patch({"input_mapping": {}, "output_mapping": {}}):
            r = self.client.post(f"{BASE}/order_engine/analyze-mapping")
        self.assertEqual(r.status_code, 400)
        self.save.assert_not_called()

    def test_analyze_mapping_success(self):
        result = {"input_mapping": {"orderNo": "order_no"}, "output_mapping": {"orderId": "order_id"},
                  "status": "ok", "issues": []}
        with self.llm_patch(result):
            r = self.client.post(f"{BASE}/order_engine/analyze-mapping", json={
                "onto_input_fields": ["orderNo"], "target_input_fields": ["order_no"],
                "onto_output_fields": ["orderId"], "target_output_fields": ["order_id"],
            })
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["status"], "ok")
        engine = self.data.data_engines[0]
        self.assertEqual(engine.input_mapping, {"orderNo": "order_no"})
        self.assertEqual(engine.output_mapping, {"orderId": "order_id"})
        self.save.assert_called_once()

    def test_analyze_mapping_drops_fields_outside_lists(self):
        """清单外的映射（UI 不可见、运行期不命中）被剔除，并以 issues + warning 回报。"""
        result = {"input_mapping": {"orderNo": "order_no", "ghost": "nope"},
                  "output_mapping": {}, "status": "ok", "issues": []}
        with self.llm_patch(result):
            r = self.client.post(f"{BASE}/order_engine/analyze-mapping", json={
                "onto_input_fields": ["orderNo"], "target_input_fields": ["order_no"],
            })
        self.assertEqual(r.status_code, 200, r.text)
        body = r.json()
        self.assertEqual(body["status"], "warning")
        self.assertEqual(len(body["issues"]), 1)
        self.assertEqual(self.data.data_engines[0].input_mapping, {"orderNo": "order_no"})

    def test_analyze_mapping_without_llm_key_503(self):
        """未配置模型是部署缺配置，按 errors.NotConfiguredError 语义返回 503（非 400）。"""
        with self.llm_patch(None, None):
            r = self.client.post(f"{BASE}/order_engine/analyze-mapping", json={})
        self.assertEqual(r.status_code, 503, r.text)
        self.assertIn("未配置 LLM API Key", r.json()["message"])
        self.save.assert_not_called()

    def test_analyze_mapping_unparsable_reply_is_soft_failure(self):
        with self.llm_patch(None, "not json"):
            r = self.client.post(f"{BASE}/order_engine/analyze-mapping", json={})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["status"], "error")
        self.assertIn("not json", r.json()["message"])
        self.save.assert_not_called()

    def test_analyze_mapping_unknown_engine_404(self):
        self.assertEqual(self.client.post(f"{BASE}/ghost/analyze-mapping", json={}).status_code, 404)

    def test_analyze_mapping_unknown_behavior_404(self):
        self.data.data_engines[0].behavior_name = "ghost"
        self.assertEqual(self.client.post(f"{BASE}/order_engine/analyze-mapping", json={}).status_code, 404)

    # ─── 调用转发 ──────────────────────────────────────────────────────────────

    def test_call_forwards_to_data_engine_executor(self):
        forward = AsyncMock(return_value={"success": True, "data": {"orderId": 1}})
        with patch.object(runtime_forward, "forward_call", new=forward):
            r = self.client.post(f"{BASE}/order_engine/call", json={"params": {"orderNo": "A1"}})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json(), {"success": True, "data": {"orderId": 1}})
        _base, path, payload, label = forward.await_args.args
        self.assertEqual(path, runtime_forward.CALL_ENGINE)
        self.assertEqual(payload, {"ontology_id": "1", "engine_name": "order_engine",
                                   "params": {"orderNo": "A1"}})
        self.assertEqual(label, "data-engine-mcp")

    def test_call_without_params_sends_empty_dict(self):
        forward = AsyncMock(return_value={"success": True, "data": None})
        with patch.object(runtime_forward, "forward_call", new=forward):
            self.client.post(f"{BASE}/order_engine/call", json={})
        self.assertEqual(forward.await_args.args[2]["params"], {})


class RuntimeForwardClientCase(unittest.TestCase):
    """转发器进程级 httpx 客户端复用（P0：避免每次调用重建连接池）。"""

    def test_长驻客户端跨调用复用(self):
        first = runtime_forward._forward_client()
        second = runtime_forward._forward_client()
        self.assertIs(first, second)

    def test_forward_call使用长驻客户端且异常映射不变(self):
        class _Resp:
            status_code = 200
            headers = {"content-type": "application/json"}

            def json(self):
                return {"success": True}

        fake = MagicMock()
        fake.post = AsyncMock(return_value=_Resp())
        original = runtime_forward._client
        runtime_forward._client = fake
        try:
            out = asyncio.run(runtime_forward.forward_call("http://up", "/call", {}, "测试服务"))
            self.assertEqual(out, {"success": True})
            fake.post.assert_awaited_once_with("http://up/call", json={})
        finally:
            runtime_forward._client = original


if __name__ == "__main__":
    unittest.main()
