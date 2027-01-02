"""阶段状态机 HTTP 集成测试（T018、T026、T033、T041）。

覆盖：
- US1：GET 线程含 stage_state 与 11 项 stages；POST /stage start 成功/幂等/409；
  POST /chat 门禁（未开始 400 不落消息、阶段定义缺失 500）与消息阶段归属；
- US2：/export 成功响应与重复导出拒绝、全部失败分支、/validate 已删除/越界消息 400、advance 状态码；
- US3：/stage modify 删除后续阶段消息与导出文档并截断 done、重做中再次修改、非法目标 400、幂等重放 200、版本过期 409；
  /stage skip 不导出跳过当前阶段（消息保留、skipped_stages 标识、重做清除标识、存量线程归一、最终阶段 400）；
- US5：多动作后 GET 恢复、幂等、双客户端旧版本不同动作冲突 409、存量线程归一落盘。
"""

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient  # noqa: E402

from errors import InternalError  # noqa: E402
from main import app  # noqa: E402
from prompts.stages import STAGE_IDS  # noqa: E402
from repositories import fs_store  # noqa: E402
from services import stage_flow, stage_state, thread_store  # noqa: E402

BASE = "/api/threads"
INITIAL = stage_state.initial_state()


class StageApiCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for patcher in (
            mock.patch("services.ONTO_MARKET_DIR", self.root),
            mock.patch("services.thread_store.resolve_ids", return_value=("1", "2")),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.client = TestClient(app, raise_server_exceptions=False)
        self.thread = thread_store.create_thread(
            title="阶段", scenario_name="场景", ontology_name="本体", version="1.0",
        )
        self.tid = self.thread["id"]

    def fresh_thread(self) -> str:
        thread = thread_store.create_thread(
            title="新线程", scenario_name="场景", ontology_name="本体", version="1.0",
        )
        return thread["id"]

    def get_thread(self, tid: str | None = None) -> dict:
        return self.client.get(f"{BASE}/{tid or self.tid}").json()

    def post_stage(self, payload: dict, tid: str | None = None):
        return self.client.post(f"{BASE}/{tid or self.tid}/stage", json=payload)

    def start(self, tid: str | None = None) -> dict:
        tid = tid or self.tid
        rev = self.get_thread(tid)["stage_state"]["revision"]
        r = self.post_stage({"action": "start", "revision": rev}, tid)
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()["stage_state"]

    def append_message(self, role: str, content: str, stage: str = "阶段0", **extra) -> int:
        data = thread_store.load_thread(self.tid)[0]
        idx = len(data.get("messages") or [])
        thread_store.append_messages(self.tid, [{
            "role": role, "content": content, "stage": stage, **extra,
        }])
        return idx

    def export(self, payload: dict, tid: str | None = None):
        return self.client.post(f"{BASE}/{tid or self.tid}/export", json=payload)

    def advance_via_api(self, tid: str | None = None) -> dict:
        tid = tid or self.tid
        st = self.get_thread(tid)["stage_state"]
        r = self.post_stage({
            "action": "advance", "revision": st["revision"], "from_stage": st["current_stage"],
        }, tid)
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()

    def export_and_advance_stage(self, content: str = "阶段需求") -> dict:
        """在当前阶段完成 开始→追加助手消息→导出→推进，返回推进后的阶段状态。"""
        st = self.start()
        self.append_message("assistant", content, stage=st["current_stage"])
        data = thread_store.load_thread(self.tid)[0]
        last_idx = len(data["messages"]) - 1
        r = self.export({
            "ontology_name": "本体", "content": content, "selected_indices": [last_idx],
            "revision": st["revision"],
        })
        self.assertEqual(r.status_code, 200, r.text)
        advanced = self.advance_via_api()
        return advanced["stage_state"]


# ─── US1 ─────────────────────────────────────────────────────────────────────

class StageApiUs1Test(StageApiCase):
    def test_get_thread_includes_stage_state_and_eleven_stages(self):
        body = self.get_thread()
        self.assertEqual(body["stage_state"], INITIAL)
        self.assertEqual(len(body["stages"]), 11)
        self.assertEqual([s["id"] for s in body["stages"]], list(STAGE_IDS))
        first = body["stages"][0]
        for key in ("id", "name", "unit", "goal", "entry", "exit"):
            self.assertIn(key, first)
            self.assertTrue(first[key])
        self.assertNotIn("prompt", first)
        self.assertNotIn("focus", first)

    def test_create_thread_initializes_stage_state(self):
        r = self.client.post(f"{BASE}", json={
            "title": "HTTP 新建", "scenario_name": "场景", "ontology_name": "本体",
        })
        self.assertEqual(r.status_code, 201, r.text)
        self.assertEqual(r.json()["stage_state"], INITIAL)
        got = self.get_thread(r.json()["id"])
        self.assertEqual(got["stage_state"], INITIAL)
        self.assertEqual(len(got["stages"]), 11)

    def test_start_success_idempotent_and_revision_conflict(self):
        r = self.post_stage({"action": "start", "revision": 0})
        self.assertEqual(r.status_code, 200, r.text)
        body = r.json()
        self.assertTrue(body["stage_state"]["intro_shown"])
        self.assertEqual(body["stage_state"]["revision"], 1)
        self.assertEqual(body["next_stage"], "阶段1A")

        # 幂等重放：不校验 revision、不变更
        again = self.post_stage({"action": "start", "revision": 999})
        self.assertEqual(again.status_code, 200)
        self.assertEqual(again.json()["stage_state"], body["stage_state"])

        # 未开始且 revision 过期 → 409
        other = self.fresh_thread()
        stale = self.post_stage({"action": "start", "revision": 5}, other)
        self.assertEqual(stale.status_code, 409, stale.text)
        self.assertEqual(stale.json()["message"], "线程阶段状态已变化，请刷新后重试")

    def test_invalid_action_is_422_and_missing_from_stage_is_400(self):
        self.assertEqual(self.post_stage({"action": "drop", "revision": 0}).status_code, 422)
        self.assertEqual(self.post_stage({"action": "start", "revision": -1}).status_code, 422)
        r = self.post_stage({"action": "advance", "revision": 0})
        self.assertEqual(r.status_code, 400, r.text)
        self.assertEqual(r.json()["message"], "缺少 from_stage")

    def test_clear_and_delete_round_blocked_while_generating(self):
        self.start()
        self.append_message("assistant", "正文")
        message_id = self.get_thread()["messages"][0]["id"]
        stage_flow.begin_chat(self.tid)
        try:
            r = self.client.post(f"{BASE}/{self.tid}/clear")
            self.assertEqual(r.status_code, 409, r.text)
            self.assertEqual(r.json()["message"], "对话生成中，请稍候重试")
            r = self.client.delete(f"{BASE}/{self.tid}/messages/{message_id}")
            self.assertEqual(r.status_code, 409, r.text)
        finally:
            stage_flow.end_chat(self.tid)
        self.assertEqual(len(self.get_thread()["messages"]), 1)

    def test_chat_blocked_before_start_and_succeeds_after_with_stage_fields(self):
        r = self.client.post(f"{BASE}/{self.tid}/chat", json={"message": "未开始"})
        self.assertEqual(r.status_code, 400, r.text)
        self.assertEqual(r.json()["message"], "请先点击「开始本阶段对话」")
        self.assertEqual(self.get_thread()["messages"], [])
        self.assertEqual(self.get_thread()["stage_state"], INITIAL)

        self.start()
        captured = {}

        async def fake_stream(llm, view, *, system_content, **kwargs):
            captured["system_content"] = system_content
            captured["view"] = view
            yield 'data: {"token": "好", "done": false}\n\n'
            yield 'data: {"token": "", "done": true}\n\n'

        with mock.patch("routers.chat.build_llm", return_value=mock.MagicMock()), \
                mock.patch("routers.chat._langchain_stream", side_effect=fake_stream):
            r = self.client.post(f"{BASE}/{self.tid}/chat", json={"message": "开始提问"})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertIn("好", r.text)
        self.assertIn("当前阶段：阶段0", captured["system_content"])

        messages = self.get_thread()["messages"]
        self.assertEqual(len(messages), 2)
        self.assertEqual(messages[0]["content"], "开始提问")
        self.assertEqual(messages[1]["content"], "好")
        for msg in messages:
            self.assertEqual(msg["stage"], "阶段0")
            self.assertNotIn("invalidated", msg)

        # 生成结束已释放忙碌：advance 返回业务 400 而非 409
        r = self.post_stage({
            "action": "advance", "revision": 1, "from_stage": "阶段0",
        })
        self.assertEqual(r.status_code, 400, r.text)
        self.assertIn("尚未导出结束", r.json()["message"])

    def test_chat_stage_definition_missing_is_500_and_does_not_append(self):
        self.start()
        with mock.patch("routers.chat.stage_prompt.build_system_prompt",
                        side_effect=InternalError("阶段定义缺失")):
            r = self.client.post(f"{BASE}/{self.tid}/chat", json={"message": "会失败"})
        self.assertEqual(r.status_code, 500, r.text)
        self.assertEqual(r.json()["message"], "阶段定义缺失")
        self.assertEqual(self.get_thread()["messages"], [])


# ─── US2 ─────────────────────────────────────────────────────────────────────

class StageApiUs2Test(StageApiCase):
    def test_export_success_rejects_repeat_and_advance_flow(self):
        self.start()
        self.append_message("assistant", "需求正文")
        r = self.export({
            "ontology_name": "本体", "content": "需求", "selected_indices": [0], "revision": 1,
        })
        self.assertEqual(r.status_code, 200, r.text)
        body = r.json()
        self.assertEqual(body["message"], "文档已生成")
        self.assertEqual(body["filename"], "本体_需求.md")
        self.assertEqual(body["stage_state"]["current_stage"], "阶段0")
        self.assertTrue(body["stage_state"]["exported_current"])
        self.assertEqual(body["stage_state"]["revision"], 2)
        self.assertEqual(body["next_stage"], "阶段1A")
        path = thread_store.thread_dir(self.tid) / body["filename"]
        self.assertTrue(path.exists())
        text = path.read_text(encoding="utf-8")
        self.assertIn("# 本体·需求", text)
        self.assertIn("需求正文", text)

        repeat = self.export({
            "ontology_name": "本体", "content": "其他", "selected_indices": [0], "revision": 2,
        })
        self.assertEqual(repeat.status_code, 400, repeat.text)
        self.assertIn("已导出结束", repeat.json()["message"])

        # advance 成功：done 追加阶段0，进入阶段1A
        adv = self.post_stage({"action": "advance", "revision": 2, "from_stage": "阶段0"})
        self.assertEqual(adv.status_code, 200, adv.text)
        st = adv.json()["stage_state"]
        self.assertEqual(st["current_stage"], "阶段1A")
        self.assertEqual(st["done_stages"], ["阶段0"])
        self.assertFalse(st["intro_shown"])
        self.assertFalse(st["exported_current"])
        self.assertEqual(st["revision"], 3)
        self.assertEqual(adv.json()["next_stage"], "阶段1B")

        # 相同请求重放（旧 revision）幂等 200
        replay = self.post_stage({"action": "advance", "revision": 2, "from_stage": "阶段0"})
        self.assertEqual(replay.status_code, 200, replay.text)
        self.assertEqual(replay.json()["stage_state"], st)

        # 正常路径旧 revision → 409；未开始推进 → 400
        stale = self.post_stage({"action": "advance", "revision": 2, "from_stage": "阶段1A"})
        self.assertEqual(stale.status_code, 409)
        not_started = self.post_stage({"action": "advance", "revision": 3, "from_stage": "阶段1A"})
        self.assertEqual(not_started.status_code, 400)
        self.assertIn("开始本阶段对话", not_started.json()["message"])

    def test_export_failure_branches_do_not_change_state(self):
        self.start()
        self.append_message("assistant", "有效内容")
        self.append_message("assistant", "被删内容", deleted_at="2026-01-01T00:00:00+00:00")
        self.append_message("assistant", "   ")
        self.append_message("user", "用户消息")

        base = {"ontology_name": "本体", "content": "需求", "selected_indices": [0], "revision": 1}
        cases = [
            ({**base, "selected_indices": []}, "请先选中一条助手回复"),
            ({**base, "selected_indices": [0, 1]}, "请先选中一条助手回复"),
            ({**base, "selected_indices": [99]}, "所选内容不可导出"),
            ({**base, "selected_indices": [1]}, "所选内容不可导出"),
            ({**base, "selected_indices": [3]}, "所选内容不可导出"),
            ({**base, "selected_indices": [2]}, "选中的内容为空，无法导出"),
            ({**base, "ontology_name": ""}, "本体名与内容均不能为空"),
            ({**base, "content": ""}, "本体名与内容均不能为空"),
            ({**base, "content": "data"}, "保留名"),
            ({**base, "content": "DATA"}, "保留名"),
            ({**base, "content": "a/b"}, "非法字符"),
            ({**base, "content": "需" * 120}, "过长"),
            ({**base, "revision": 99}, "线程阶段状态已变化"),
        ]
        for payload, keyword in cases:
            r = self.export(payload)
            self.assertIn(r.status_code, (400, 409), f"{payload} -> {r.text}")
            self.assertIn(keyword, r.json()["message"], f"{payload} -> {r.text}")
        self.assertEqual(self.get_thread()["stage_state"]["revision"], 1)
        self.assertFalse(self.get_thread()["stage_state"]["exported_current"])
        self.assertFalse((thread_store.thread_dir(self.tid) / "本体_需求.md").exists())

        # 版本为空 → 400
        thread_store.patch_thread(self.tid, version="")
        r = self.export(base)
        self.assertEqual(r.status_code, 400, r.text)
        self.assertIn("版本不能为空", r.json()["message"])

        # revision 过期（业务 409）
        thread_store.patch_thread(self.tid, version="1.0")
        stale = self.export({**base, "revision": 99})
        self.assertEqual(stale.status_code, 409, stale.text)
        self.assertEqual(stale.json()["message"], "线程阶段状态已变化，请刷新后重试")

        # 忙碌 → 409
        stage_flow.begin_chat(self.tid)
        try:
            busy = self.export(base)
        finally:
            stage_flow.end_chat(self.tid)
        self.assertEqual(busy.status_code, 409, busy.text)
        self.assertIn("对话生成中", busy.json()["message"])
        self.assertEqual(self.get_thread()["stage_state"]["revision"], 1)

    def test_validate_rejects_deleted_and_out_of_range(self):
        self.append_message("assistant", "有效")
        self.append_message("assistant", "已删", deleted_at="2026-01-01T00:00:00+00:00")
        for indices in ([1], [99]):
            r = self.client.post(f"{BASE}/{self.tid}/validate", json={"selected_indices": indices})
            self.assertEqual(r.status_code, 400, r.text)
            self.assertEqual(r.json()["message"], "所选消息不存在或已删除")


# ─── US3 ─────────────────────────────────────────────────────────────────────

class StageApiUs3Test(StageApiCase):
    def test_modify_normal_invalidates_later_and_truncates_done(self):
        # 阶段0 完成推进 → 阶段1A 完成推进 → 阶段1B
        st0 = self.export_and_advance_stage("领域聚焦")
        self.assertEqual(st0["current_stage"], "阶段1A")
        st1 = self.export_and_advance_stage("概念清单")
        self.assertEqual(st1["current_stage"], "阶段1B")
        self.assertEqual(st1["done_stages"], ["阶段0", "阶段1A"])
        self.assertEqual(st1["revision"], 6)

        self.append_message("assistant", "阶段1A已确认", stage="阶段1A")
        self.append_message("assistant", "阶段1B草稿", stage="阶段1B")
        self.append_message("assistant", "阶段2A草稿", stage="阶段2A")

        r = self.post_stage({"action": "modify", "revision": 6, "stage": "阶段1A"})
        self.assertEqual(r.status_code, 200, r.text)
        body = r.json()
        st = body["stage_state"]
        self.assertEqual(st["current_stage"], "阶段1A")
        self.assertEqual(st["done_stages"], ["阶段0", "阶段1A"])
        self.assertEqual(st["invalidated_stages"], list(STAGE_IDS[2:]))
        self.assertFalse(st["intro_shown"])
        self.assertFalse(st["exported_current"])
        self.assertEqual(st["revision"], 7)
        self.assertEqual(body["next_stage"], "阶段1B")

        messages = self.get_thread()["messages"]
        self.assertEqual([m["stage"] for m in messages], ["阶段0", "阶段1A", "阶段1A"])
        self.assertEqual(
            [m["content"] for m in messages],
            ["领域聚焦", "概念清单", "阶段1A已确认"],
        )
        self.assertTrue(all("invalidated" not in m for m in messages))

        # 幂等重放：旧 revision 仍 200 且状态不变
        replay = self.post_stage({"action": "modify", "revision": 0, "stage": "阶段1A"})
        self.assertEqual(replay.status_code, 200, replay.text)
        self.assertEqual(replay.json()["stage_state"], st)

        # 重做中目标阶段已在 done_stages 且已开始对话 → 再次 modify 走正常路径
        started = self.post_stage({"action": "start", "revision": 7})
        self.assertEqual(started.status_code, 200, started.text)
        self.assertTrue(started.json()["stage_state"]["intro_shown"])
        again = self.post_stage({"action": "modify", "revision": 8, "stage": "阶段1A"})
        self.assertEqual(again.status_code, 200, again.text)
        self.assertEqual(again.json()["stage_state"]["revision"], 9)
        self.assertFalse(again.json()["stage_state"]["intro_shown"])
        self.assertEqual(again.json()["stage_state"]["invalidated_stages"], list(STAGE_IDS[2:]))

    def test_modify_illegal_targets_and_stale_revision(self):
        self.start()
        cases = [
            ({"action": "modify", "revision": 1, "stage": "不存在"}, "目标阶段不存在"),
            ({"action": "modify", "revision": 1, "stage": "阶段1A"}, "只能修改已完成阶段"),
            ({"action": "modify", "revision": 99, "stage": "阶段0"}, "线程阶段状态已变化"),
        ]
        for payload, keyword in cases:
            r = self.post_stage(payload)
            self.assertEqual(r.status_code, 409 if "99" in str(payload) else 400, r.text)
            self.assertIn(keyword, r.json()["message"])
        # 目标在失效阶段 → 400「已失效阶段需按顺序重做」
        st = {
            **INITIAL, "current_stage": "阶段1A", "done_stages": ["阶段0", "阶段1A"],
            "invalidated_stages": list(STAGE_IDS[2:]), "revision": 5,
        }

        def _mutator(thread: dict):
            thread["stage_state"] = st
            return None, True

        thread_store.mutate_thread(self.tid, _mutator)
        r = self.post_stage({"action": "modify", "revision": 5, "stage": "阶段2A"})
        self.assertEqual(r.status_code, 400, r.text)
        self.assertIn("已失效阶段需按顺序重做", r.json()["message"])


# ─── US3：跳过当前阶段（不导出、消息保留、skipped_stages 标识） ────────────────

class StageApiSkipTest(StageApiCase):
    def test_skip_without_export_keeps_messages_and_marks_skipped(self):
        self.start()
        self.append_message("assistant", "阶段0对话内容")
        r = self.post_stage({"action": "skip", "revision": 1, "from_stage": "阶段0"})
        self.assertEqual(r.status_code, 200, r.text)
        body = r.json()
        st = body["stage_state"]
        self.assertEqual(st["current_stage"], "阶段1A")
        self.assertEqual(st["done_stages"], ["阶段0"])
        self.assertEqual(st["skipped_stages"], ["阶段0"])
        self.assertFalse(st["intro_shown"])
        self.assertFalse(st["exported_current"])
        self.assertEqual(st["revision"], 2)
        self.assertEqual(body["next_stage"], "阶段1B")

        # 消息保留（方案A：不删，供后续阶段上下文与回看）
        messages = self.get_thread()["messages"]
        self.assertEqual([m["content"] for m in messages], ["阶段0对话内容"])

        # 跳过后下一阶段可正常开始对话（系统提示词取新阶段）
        started = self.post_stage({"action": "start", "revision": 2})
        self.assertEqual(started.status_code, 200, started.text)
        self.assertTrue(started.json()["stage_state"]["intro_shown"])

        # 幂等重放：在新阶段已开始对话后重放（revision 过期且非重放形态）→ 409
        replay_after_start = self.post_stage({"action": "skip", "revision": 1, "from_stage": "阶段0"})
        self.assertEqual(replay_after_start.status_code, 409, replay_after_start.text)

        # 未受后续动作影响的重放：旧 revision 仍 200 且状态不变
        fresh = self.fresh_thread()
        self.start(fresh)
        first_skip = self.post_stage({"action": "skip", "revision": 1, "from_stage": "阶段0"}, fresh)
        self.assertEqual(first_skip.status_code, 200, first_skip.text)
        replay = self.post_stage({"action": "skip", "revision": 1, "from_stage": "阶段0"}, fresh)
        self.assertEqual(replay.status_code, 200, replay.text)
        self.assertEqual(replay.json()["stage_state"], first_skip.json()["stage_state"])

    def test_skip_before_start_is_allowed_and_final_stage_is_400(self):
        # 未点击「开始本阶段对话」也可跳过（跳过=不做该阶段）
        r = self.post_stage({"action": "skip", "revision": 0, "from_stage": "阶段0"})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["stage_state"]["current_stage"], "阶段1A")

        # 最终阶段无下一阶段 → 400（把线程置为最终阶段再跳过）
        t = self.fresh_thread()
        final_state = {**INITIAL, "current_stage": STAGE_IDS[-1], "done_stages": list(STAGE_IDS[:-1]), "revision": 0}

        def _mutator(thread: dict):
            thread["stage_state"] = final_state
            return None, True

        thread_store.mutate_thread(t, _mutator)
        final = self.post_stage({"action": "skip", "revision": 0, "from_stage": STAGE_IDS[-1]}, t)
        self.assertEqual(final.status_code, 400, final.text)
        self.assertEqual(final.json()["message"], "已是最终阶段，无下一阶段")

    def test_skip_illegal_from_stage_and_missing_from_stage(self):
        self.start()
        r = self.post_stage({"action": "skip", "revision": 1, "from_stage": "阶段1A"})
        self.assertEqual(r.status_code, 400, r.text)
        self.assertEqual(r.json()["message"], "只能跳过当前阶段")
        stale = self.post_stage({"action": "skip", "revision": 99, "from_stage": "阶段0"})
        self.assertEqual(stale.status_code, 409, stale.text)
        missing = self.post_stage({"action": "skip", "revision": 1})
        self.assertEqual(missing.status_code, 400, missing.text)
        self.assertEqual(missing.json()["message"], "缺少 from_stage")

    def test_modify_back_to_skipped_stage_clears_skip_mark(self):
        self.start()
        skipped = self.post_stage({"action": "skip", "revision": 1, "from_stage": "阶段0"})
        self.assertEqual(skipped.status_code, 200, skipped.text)
        rev = skipped.json()["stage_state"]["revision"]

        # 回跳到被跳过的阶段0 重做：skipped_stages 移除阶段0，后续失效
        mod = self.post_stage({"action": "modify", "revision": rev, "stage": "阶段0"})
        self.assertEqual(mod.status_code, 200, mod.text)
        st = mod.json()["stage_state"]
        self.assertEqual(st["current_stage"], "阶段0")
        self.assertEqual(st["skipped_stages"], [])
        self.assertEqual(st["invalidated_stages"], list(STAGE_IDS[1:]))

        # 重做完成后正常导出推进：阶段0 不再出现在 skipped_stages
        started = self.start()
        self.append_message("assistant", "重做内容")
        exp = self.export({
            "ontology_name": "本体", "content": "重做需求", "selected_indices": [0], "revision": started["revision"],
        })
        self.assertEqual(exp.status_code, 200, exp.text)
        adv = self.advance_via_api()
        self.assertEqual(adv["stage_state"]["skipped_stages"], [])

    def test_legacy_state_without_skipped_field_normalizes(self):
        # 存量线程无 skipped_stages 字段：归一补空且不报错
        t = self.fresh_thread()
        raw = fs_store.read_json(thread_store.thread_dir(t) / ".data.json")
        raw["stage_state"].pop("skipped_stages", None)
        thread_store.save_thread(raw)
        body = self.get_thread(t)
        self.assertEqual(body["stage_state"]["skipped_stages"], [])
        st = body["stage_state"]
        r = self.post_stage({"action": "skip", "revision": st["revision"], "from_stage": st["current_stage"]}, t)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["stage_state"]["skipped_stages"], ["阶段0"])


# ─── US5 ─────────────────────────────────────────────────────────────────────

class StageApiUs5Test(StageApiCase):
    def test_state_persists_across_requests_and_idempotent_repeats(self):
        self.start()
        self.append_message("assistant", "阶段0内容")
        exp = self.export({
            "ontology_name": "本体", "content": "需求", "selected_indices": [0], "revision": 1,
        })
        self.assertEqual(exp.status_code, 200, exp.text)
        adv = self.advance_via_api()
        self.assertEqual(adv["stage_state"]["revision"], 3)
        got = self.get_thread()["stage_state"]
        self.assertEqual(got, {
            "current_stage": "阶段1A",
            "done_stages": ["阶段0"],
            "invalidated_stages": [],
            "skipped_stages": [],
            "intro_shown": False,
            "exported_current": False,
            "revision": 3,
        })
        # 重复 start 幂等
        first = self.post_stage({"action": "start", "revision": 3}).json()["stage_state"]
        second = self.post_stage({"action": "start", "revision": 3}).json()["stage_state"]
        self.assertEqual(first, second)
        self.assertEqual(first["revision"], 4)
        # modify 后 GET 恢复：回到阶段0，后续全部失效
        mod = self.post_stage({"action": "modify", "revision": 4, "stage": "阶段0"})
        self.assertEqual(mod.status_code, 200, mod.text)
        got2 = self.get_thread()["stage_state"]
        self.assertEqual(got2["current_stage"], "阶段0")
        self.assertEqual(got2["done_stages"], ["阶段0"])
        self.assertEqual(got2["invalidated_stages"], list(STAGE_IDS[1:]))
        self.assertFalse(got2["intro_shown"])
        self.assertFalse(got2["exported_current"])
        self.assertEqual(got2["revision"], 5)
        # 修改重放
        replay = self.post_stage({"action": "modify", "revision": 999, "stage": "阶段0"})
        self.assertEqual(replay.status_code, 200, replay.text)
        self.assertEqual(replay.json()["stage_state"], got2)

    def test_two_clients_same_old_revision_different_actions_second_gets_409(self):
        # 推进到阶段1A：start(1) → export(2) → advance(3)
        self.start()
        self.append_message("assistant", "阶段0内容")
        self.assertEqual(self.export({
            "ontology_name": "本体", "content": "需求", "selected_indices": [0], "revision": 1,
        }).status_code, 200)
        self.assertEqual(self.advance_via_api()["stage_state"]["revision"], 3)

        # 客户端 A：基于 revision 3 执行 start → 200，revision 4
        a = self.post_stage({"action": "start", "revision": 3})
        self.assertEqual(a.status_code, 200, a.text)
        state_after_a = a.json()["stage_state"]
        self.assertEqual(state_after_a["revision"], 4)

        # 客户端 B：仍用旧 revision 3 执行 modify（不同动作，非幂等重放）→ 409 且状态不变
        b = self.post_stage({"action": "modify", "revision": 3, "stage": "阶段0"})
        self.assertEqual(b.status_code, 409, b.text)
        self.assertEqual(b.json()["message"], "线程阶段状态已变化，请刷新后重试")
        self.assertEqual(self.get_thread()["stage_state"], state_after_a)

    def test_legacy_thread_normalized_and_persisted_on_get(self):
        t = thread_store.create_thread(
            title="存量", scenario_name="场景", ontology_name="本体", version="1.0",
        )
        tid = t["id"]
        thread_store.append_messages(tid, [
            {"role": "user", "content": "旧问题", "timestamp": "", "id": "m1"},
            {"role": "assistant", "content": "旧回答", "timestamp": "", "id": "m2"},
        ])
        raw = fs_store.read_json(thread_store.thread_dir(tid) / ".data.json")
        raw.pop("stage_state", None)
        for msg in raw["messages"]:
            msg.pop("stage", None)
        thread_store.save_thread(raw)

        r = self.client.get(f"{BASE}/{tid}")
        self.assertEqual(r.status_code, 200, r.text)
        body = r.json()
        self.assertEqual(body["stage_state"], INITIAL)
        self.assertEqual([m["stage"] for m in body["messages"]], ["阶段0", "阶段0"])
        self.assertTrue(all("invalidated" not in m for m in body["messages"]))

        disk = fs_store.read_json(thread_store.thread_dir(tid) / ".data.json")
        self.assertEqual(disk["stage_state"], INITIAL)
        self.assertEqual([m["stage"] for m in disk["messages"]], ["阶段0", "阶段0"])


if __name__ == "__main__":
    unittest.main()
