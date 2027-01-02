"""人机定稿轮次删除契约测试（spec 017）。

覆盖：
- 软删除整轮（user+assistant），保留数组下标与稳定 id；
- 删除后 build_view / 下一轮 /chat 不再包含被删内容；
- 已归档轮次拒绝删除；
- 不存在 / 已删除 / 不属于任何轮次 / 旧消息缺 id 回填等边界；
- /export、/validate 跳过已删消息；验证结果保存不整份覆盖消息。
"""

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient  # noqa: E402

from main import app  # noqa: E402
from services import context_compactor as cc  # noqa: E402
from services import stage_flow, thread_store  # noqa: E402

BASE = "/api/threads"


class RoundDeleteCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        for patcher in (
            mock.patch("services.ONTO_MARKET_DIR", self.root),
            mock.patch("services.thread_store.resolve_ids", return_value=("1", "2")),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.client = TestClient(app, raise_server_exceptions=False)
        self.thread = thread_store.create_thread(
            title="已有标题", scenario_name="场景", ontology_name="本体", version="1.0",
        )
        self.tid = self.thread["id"]
        self.ids = []
        for i in range(1, 4):
            added = thread_store.append_messages(self.tid, [
                {"role": "user", "content": f"第{i}问"},
                {"role": "assistant", "content": f"第{i}答"},
            ])
            self.ids.append([added[0]["id"], added[1]["id"]])
        stage_flow.run_action(self.tid, "start", revision=0)

    def data(self) -> dict:
        return thread_store.load_thread(self.tid)[0]

    def delete(self, message_id: str):
        return self.client.delete(f"{BASE}/{self.tid}/messages/{message_id}")


class DeleteRoundApiTest(RoundDeleteCase):
    def test_删除整轮并清理验证结果与后续上下文(self):
        thread_store.patch_thread(
            self.tid,
            validate_result={"result": "旧验证结论", "updated_at": "t"},
            context={"summary": "暂无归档", "covered_until": 0},
        )
        # 用助手消息触发：应连同该轮 user 一起软删
        r = self.delete(self.ids[1][1])
        self.assertEqual(r.status_code, 200, r.text)
        body = r.json()
        self.assertEqual(len(body["messages"]), 6, "软删保留数组占位，下标基准不变")
        self.assertNotIn("deleted_at", body["messages"][0])
        self.assertNotIn("deleted_at", body["messages"][1])
        self.assertTrue(body["messages"][2].get("deleted_at"))
        self.assertTrue(body["messages"][3].get("deleted_at"))
        self.assertNotIn("deleted_at", body["messages"][4])
        self.assertNotIn("deleted_at", body["messages"][5])
        self.assertIsNone(body.get("validate_result"))
        self.assertEqual(self.data()["context"]["summary"], "暂无归档")

        data = self.data()
        self.assertEqual(cc.round_count(data["messages"]), 2)
        view, _ = cc.build_view(data)
        self.assertEqual([m["content"] for m in view], ["第1问", "第1答", "第3问", "第3答"])
        self.assertNotIn("第2问", cc.render_dialogue(data["messages"]))
        self.assertNotIn("第2答", cc.render_dialogue(data["messages"]))

    def test_删除的轮次不会进入下一轮模型上下文(self):
        self.assertEqual(self.delete(self.ids[1][0]).status_code, 200)
        captured = {}

        async def fake_langchain(llm, view, **kwargs):
            captured["view"] = view
            yield 'data: {"token": "好", "done": false}\n\n'
            yield 'data: {"token": "", "done": true}\n\n'

        with mock.patch("routers.chat.build_llm", return_value=mock.MagicMock()), \
                mock.patch("routers.chat._langchain_stream", side_effect=fake_langchain):
            r = self.client.post(f"{BASE}/{self.tid}/chat", json={"message": "第4问"})
        self.assertEqual(r.status_code, 200, r.text)
        contents = [m["content"] for m in captured["view"]]
        self.assertIn("第1问", contents)
        self.assertIn("第3问", contents)
        self.assertIn("第4问", contents)
        self.assertNotIn("第2问", contents)
        self.assertNotIn("第2答", contents)

    def test_已归档轮次拒绝删除_未归档轮次可删(self):
        thread_store.patch_thread(self.tid, context={
            "summary": "第1轮摘要", "covered_until": 2, "archived_rounds": 1,
        })
        r = self.delete(self.ids[0][0])
        self.assertEqual(r.status_code, 400, r.text)
        self.assertIn("已归档", r.json()["message"])
        self.assertNotIn("deleted_at", self.data()["messages"][0])

        r = self.delete(self.ids[1][0])
        self.assertEqual(r.status_code, 200, r.text)
        self.assertTrue(self.data()["messages"][2].get("deleted_at"))

    def test_不存在或已删除的消息返回404(self):
        self.assertEqual(self.delete("no-such-id").status_code, 404)
        first = self.delete(self.ids[0][0])
        self.assertEqual(first.status_code, 200)
        second = self.delete(self.ids[0][0])
        self.assertEqual(second.status_code, 404)

    def test_孤立助手消息不属于任何轮次返回400(self):
        added = thread_store.append_messages(self.tid, [{"role": "assistant", "content": "孤立"}])
        # 该消息位于末尾，前面最近的可用 user 是第3问：会归入第3轮 → 用新线程构造真正孤立场景
        fresh = thread_store.create_thread(
            title="孤立", scenario_name="场景", ontology_name="本体", version="1.0",
        )
        orphan = thread_store.append_messages(fresh["id"], [{"role": "assistant", "content": "孤立"}])
        r = self.client.delete(f"{BASE}/{fresh['id']}/messages/{orphan[0]['id']}")
        self.assertEqual(r.status_code, 400, r.text)
        self.assertEqual(added[0]["role"], "assistant")

    def test_旧消息缺id时读取回填稳定id并可删除(self):
        data = self.data()
        data["messages"] = [
            {"role": "user", "content": "旧问", "timestamp": ""},
            {"role": "assistant", "content": "旧答", "timestamp": ""},
        ]
        data.pop("updated_at_bak", None)
        thread_store.save_thread(data)

        r = self.client.get(f"{BASE}/{self.tid}")
        self.assertEqual(r.status_code, 200, r.text)
        msgs = r.json()["messages"]
        self.assertTrue(msgs[0].get("id"))
        self.assertTrue(msgs[1].get("id"))
        self.assertNotEqual(msgs[0]["id"], msgs[1]["id"])
        # 回填结果已持久化
        self.assertEqual(self.data()["messages"][0]["id"], msgs[0]["id"])

        r = self.delete(msgs[0]["id"])
        self.assertEqual(r.status_code, 200, r.text)
        self.assertTrue(r.json()["messages"][1].get("deleted_at"))

    def test_导出与验证跳过已删除轮次(self):
        self.assertEqual(self.delete(self.ids[0][0]).status_code, 200)
        # 导出已删轮次的助手消息 → 选中的内容为空 400
        r = self.client.post(f"{BASE}/{self.tid}/export", json={
            "ontology_name": "本体", "content": "需求", "selected_indices": [1], "revision": 1,
        })
        self.assertEqual(r.status_code, 400, r.text)
        # 验证已删轮次的助手消息 → 统一按不存在/已删除拒绝
        r = self.client.post(f"{BASE}/{self.tid}/validate", json={"selected_indices": [1]})
        self.assertEqual(r.status_code, 400, r.text)
        self.assertEqual(r.json()["message"], "所选消息不存在或已删除")

        # 未删轮次仍可导出
        r = self.client.post(f"{BASE}/{self.tid}/export", json={
            "ontology_name": "本体", "content": "需求", "selected_indices": [5], "revision": 1,
        })
        self.assertEqual(r.status_code, 200, r.text)
        written = (thread_store.thread_dir(self.tid) / r.json()["filename"]).read_text(encoding="utf-8")
        self.assertIn("第3答", written)
        self.assertNotIn("第1答", written)

    def test_流式回填已软删消息不会复活内容到上下文(self):
        self.assertEqual(self.delete(self.ids[0][0]).status_code, 200)
        updated = thread_store.update_message(self.tid, self.ids[0][1], content="追加的回填")
        self.assertTrue(updated.get("deleted_at"))
        view, _ = cc.build_view(self.data())
        self.assertNotIn("追加的回填", [m["content"] for m in view])


if __name__ == "__main__":
    unittest.main()
