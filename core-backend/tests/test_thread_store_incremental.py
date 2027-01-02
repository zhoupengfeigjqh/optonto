"""需求线程增量写入（并发安全）测试。

覆盖 ``thread_store.append_messages / update_message / patch_thread``，以及
``POST /api/threads/{id}/chat`` 在「流式回复期间出现其他写入」时不丢消息。

背景：``save_thread`` 是整份覆盖。旧实现从请求开始持有一份快照、LLM 回复结束
（数十秒后）整份写回，期间其他窗口追加的消息会被覆盖掉。本测试把「另一个窗口
在回复中途写入」压在流式生成器内部，结果完全确定，不依赖时序。

运行：
    cd core-backend && .venv/Scripts/python.exe -m pytest tests/test_thread_store_incremental.py -q
"""

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient  # noqa: E402

from errors import NotFoundError  # noqa: E402
from main import app  # noqa: E402
from services import stage_flow, thread_store  # noqa: E402


class ThreadCase(unittest.TestCase):
    """统一夹具：线程目录指向临时目录，身份解析打桩，不触碰真实 .data。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

        self.patches = [
            mock.patch("services.ONTO_MARKET_DIR", self.root),
            mock.patch("services.thread_store.resolve_ids", return_value=("1", "2")),
        ]
        for patcher in self.patches:
            patcher.start()
            self.addCleanup(patcher.stop)

        self.thread = thread_store.create_thread(
            title="新对话",
            scenario_name="订单场景",
            ontology_name="订单排程",
            version="1.0",
        )
        self.tid = self.thread["id"]
        # 阶段门禁要求先开始本阶段对话（intro_shown=true）
        stage_flow.run_action(self.tid, "start", revision=0)

    def messages(self) -> list[dict]:
        return thread_store.load_thread(self.tid)[0]["messages"]

    def contents(self) -> list[str]:
        return [m["content"] for m in self.messages()]


class AppendMessagesTest(ThreadCase):
    def test_append_fills_id_and_timestamp(self):
        added = thread_store.append_messages(self.tid, [{"role": "user", "content": "问"}])
        self.assertEqual(len(added), 1)
        self.assertTrue(added[0]["id"])
        self.assertTrue(added[0]["timestamp"])
        self.assertEqual(self.contents(), ["问"])

    def test_append_does_not_clobber_later_write(self):
        """A 读快照 → B 追加 → A 追加：B 的消息必须还在（整份回写会丢）。"""
        snapshot, _, _ = thread_store.load_thread(self.tid)
        self.assertEqual(snapshot["messages"], [])

        thread_store.append_messages(self.tid, [{"role": "user", "content": "B 的提问"}])
        thread_store.append_messages(self.tid, [{"role": "user", "content": "A 的提问"}])

        self.assertEqual(self.contents(), ["B 的提问", "A 的提问"])


class UpdateMessageTest(ThreadCase):
    def test_update_by_id_touches_only_target(self):
        added = thread_store.append_messages(self.tid, [
            {"role": "user", "content": "问"},
            {"role": "assistant", "content": ""},
        ])
        updated = thread_store.update_message(self.tid, added[1]["id"], content="答")

        self.assertEqual(updated["content"], "答")
        self.assertEqual(self.contents(), ["问", "答"])

    def test_update_keeps_messages_appended_after_snapshot(self):
        added = thread_store.append_messages(self.tid, [{"role": "assistant", "content": ""}])
        thread_store.append_messages(self.tid, [{"role": "user", "content": "另一个窗口"}])
        thread_store.update_message(self.tid, added[0]["id"], content="答")

        self.assertEqual(self.contents(), ["答", "另一个窗口"])

    def test_unknown_id_raises_not_found(self):
        with self.assertRaises(NotFoundError):
            thread_store.update_message(self.tid, "no-such-id", content="x")


class PatchThreadTest(ThreadCase):
    def test_patch_only_touches_given_fields(self):
        thread_store.append_messages(self.tid, [{"role": "user", "content": "问"}])
        thread_store.patch_thread(self.tid, last_error={"message": "boom", "at": "t"})

        data = thread_store.load_thread(self.tid)[0]
        self.assertEqual(data["last_error"]["message"], "boom")
        self.assertEqual(data["version"], "1.0")
        self.assertEqual([m["content"] for m in data["messages"]], ["问"])

    def test_mark_documented_by_id_keeps_concurrent_message(self):
        thread_store.append_messages(self.tid, [{"role": "user", "content": "问"}])
        thread_store.append_messages(self.tid, [{"role": "user", "content": "并发写入"}])

        thread_store.mark_documented(self.tid)

        data = thread_store.load_thread(self.tid)[0]
        self.assertEqual(data["status"], "documented")
        self.assertEqual([m["content"] for m in data["messages"]], ["问", "并发写入"])


class ChatStreamConcurrencyTest(ThreadCase):
    """端到端：流式回复中途有别的写入，结束后两者都必须存在。"""

    def setUp(self):
        super().setUp()
        self.client = TestClient(app, raise_server_exceptions=False)

    def test_stream_does_not_clobber_concurrent_append(self):
        tid = self.tid

        async def fake_stream(_prompt):
            yield 'data: {"token": "A1", "done": false}\n\n'
            # 模拟另一个窗口在回复过程中写入（服务端确定发生时点）
            thread_store.append_messages(tid, [{"role": "user", "content": "另一个窗口"}])
            yield 'data: {"token": "A2", "done": false}\n\n'
            yield 'data: {"token": "", "done": true}\n\n'

        with mock.patch("routers.chat.build_llm", return_value=None), \
                mock.patch("routers.chat._mock_stream", fake_stream):
            resp = self.client.post(f"/api/threads/{tid}/chat", json={"message": "第一问"})

        self.assertEqual(resp.status_code, 200)

        msgs = self.messages()
        self.assertEqual([m["content"] for m in msgs], ["第一问", "A1A2", "另一个窗口"])

        assistant = [m for m in msgs if m["role"] == "assistant"]
        self.assertEqual(len(assistant), 1)
        self.assertTrue(assistant[0]["id"])

    def test_client_disconnect_still_persists_partial_answer(self):
        """生成器被提前关闭（客户端断开）时，已收到的部分也要落盘。"""
        tid = self.tid

        async def fake_stream(_prompt):
            yield 'data: {"token": "半", "done": false}\n\n'
            yield 'data: {"token": "句", "done": false}\n\n'

        with mock.patch("routers.chat.build_llm", return_value=None), \
                mock.patch("routers.chat._mock_stream", fake_stream):
            with self.client.stream("POST", f"/api/threads/{tid}/chat",
                                    json={"message": "第一问"}) as resp:
                self.assertEqual(resp.status_code, 200)
                # 只读第一块就退出 with，服务端生成器被 close → finally 兜底落盘
                for _line in resp.iter_lines():
                    break

        msgs = self.messages()
        assistant = [m for m in msgs if m["role"] == "assistant"]
        self.assertEqual(len(assistant), 1)
        self.assertIn("半", assistant[0]["content"])


if __name__ == "__main__":
    unittest.main()
