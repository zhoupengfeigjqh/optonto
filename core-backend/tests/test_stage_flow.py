"""阶段导出 / 推进 / 修改与存储并发服务层测试（T025、T032、T042）。

覆盖：
- 导出成功原子更新（文件 + exported_current + revision）、写文件/写回失败回滚、busy 409；
- advance 前置条件、幂等重放、自动解除下一阶段失效、最终阶段边界；
- modify 删除后续阶段消息与导出文档（含同名 yaml）并落盘、目标阶段保留、重做进入失效阶段、
  阶段6 边界与幂等重放；
- normalize 变化落盘 / 无变化不写盘、mutate_thread 并发串行与异常不改写、busy 释放后可操作。
"""

import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from errors import InvalidInputError, ResourceConflictError  # noqa: E402
from prompts.stages import STAGE_IDS  # noqa: E402
from repositories import fs_store  # noqa: E402
from services import stage_flow, stage_state, thread_export, thread_store  # noqa: E402


def state_of(current_stage: str, *, done=None, invalidated=None, intro=False, exported=False, revision=1) -> dict:
    idx = STAGE_IDS.index(current_stage)
    if done is None:
        done = list(STAGE_IDS[:idx])
    return {
        "current_stage": current_stage,
        "done_stages": list(done),
        "invalidated_stages": list(invalidated or []),
        "intro_shown": intro,
        "exported_current": exported,
        "revision": revision,
    }


class StageFlowCase(unittest.TestCase):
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
        self.thread = thread_store.create_thread(
            title="流程", scenario_name="场景", ontology_name="本体", version="1.0",
        )
        self.tid = self.thread["id"]

    def set_state(self, **kwargs) -> dict:
        state = state_of(**kwargs)

        def _mutator(thread: dict):
            thread["stage_state"] = state
            return state, True

        return thread_store.mutate_thread(self.tid, _mutator)

    def add_message(self, role: str, content: str, stage: str = "阶段0") -> int:
        data = thread_store.load_thread(self.tid)[0]
        idx = len(data.get("messages") or [])
        thread_store.append_messages(self.tid, [
            {"role": role, "content": content, "stage": stage},
        ])
        return idx

    def export(self, revision: int, indices=None, content: str = "需求", ontology_name: str = "本体") -> dict:
        return thread_export.export_thread(
            self.tid, ontology_name=ontology_name, content=content,
            selected_indices=[0] if indices is None else indices, revision=revision,
        )

    def disk(self) -> dict:
        return fs_store.read_json(thread_store.thread_dir(self.tid) / ".data.json")


class ExportFlowTest(StageFlowCase):
    def test_export_success_is_atomic_and_does_not_advance(self):
        self.set_state(current_stage="阶段0", intro=True, revision=1)
        self.add_message("assistant", "需求正文")
        result = self.export(1)
        self.assertEqual(result["message"], "文档已生成")
        self.assertEqual(result["filename"], "本体_需求.md")
        self.assertEqual(result["next_stage"], "阶段1A")
        self.assertTrue(result["stage_state"]["exported_current"])
        self.assertEqual(result["stage_state"]["revision"], 2)
        self.assertEqual(result["stage_state"]["current_stage"], "阶段0")
        self.assertEqual(result["stage_state"]["done_stages"], [])
        path = thread_store.thread_dir(self.tid) / result["filename"]
        text = path.read_text(encoding="utf-8")
        self.assertIn("# 本体·需求", text)
        self.assertIn("版本：1.0", text)
        self.assertIn("需求正文", text)
        disk = self.disk()
        self.assertTrue(disk["stage_state"]["exported_current"])
        self.assertEqual(disk["stage_state"]["revision"], 2)
        self.assertEqual(disk["status"], "documented")

    def test_export_file_write_failure_keeps_state(self):
        self.set_state(current_stage="阶段0", intro=True, revision=1)
        self.add_message("assistant", "需求正文")
        with mock.patch("services.thread_store.write_requirement_md", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                self.export(1)
        disk = self.disk()
        self.assertFalse(disk["stage_state"]["exported_current"])
        self.assertEqual(disk["stage_state"]["revision"], 1)
        self.assertFalse((thread_store.thread_dir(self.tid) / "本体_需求.md").exists())

    def test_export_thread_writeback_failure_restores_existing_file(self):
        self.set_state(current_stage="阶段0", intro=True, revision=1)
        self.add_message("assistant", "新正文")
        old_path = thread_store.thread_dir(self.tid) / "本体_需求.md"
        fs_store.write_text(old_path, "旧文档内容")
        with mock.patch("services.thread_store.save_thread", side_effect=OSError("write failed")):
            with self.assertRaises(OSError):
                self.export(1)
        self.assertEqual(old_path.read_text(encoding="utf-8"), "旧文档内容")
        disk = self.disk()
        self.assertFalse(disk["stage_state"]["exported_current"])
        self.assertEqual(disk["stage_state"]["revision"], 1)

    def test_export_thread_writeback_failure_removes_new_file(self):
        self.set_state(current_stage="阶段0", intro=True, revision=1)
        self.add_message("assistant", "新正文")
        with mock.patch("services.thread_store.save_thread", side_effect=OSError("write failed")):
            with self.assertRaises(OSError):
                self.export(1)
        self.assertFalse((thread_store.thread_dir(self.tid) / "本体_需求.md").exists())

    def test_export_busy_returns_409(self):
        self.set_state(current_stage="阶段0", intro=True, revision=1)
        self.add_message("assistant", "正文")
        stage_flow.begin_chat(self.tid)
        try:
            with self.assertRaises(ResourceConflictError) as ctx:
                self.export(1)
            self.assertEqual(ctx.exception.status_code, 409)
            self.assertIn("对话生成中", str(ctx.exception.detail))
        finally:
            stage_flow.end_chat(self.tid)


class AdvanceFlowTest(StageFlowCase):
    def test_advance_preconditions(self):
        self.set_state(current_stage="阶段0", intro=False, exported=False, revision=1)
        with self.assertRaises(InvalidInputError) as e1:
            stage_flow.run_action(self.tid, "advance", revision=1, from_stage="阶段0")
        self.assertIn("开始本阶段对话", str(e1.exception.detail))

        self.set_state(current_stage="阶段0", intro=True, exported=False, revision=1)
        with self.assertRaises(InvalidInputError) as e2:
            stage_flow.run_action(self.tid, "advance", revision=1, from_stage="阶段0")
        self.assertIn("尚未导出结束", str(e2.exception.detail))

    def test_advance_final_stage_rejected(self):
        self.set_state(current_stage="阶段6", intro=True, exported=True, revision=5)
        with self.assertRaises(InvalidInputError) as e:
            stage_flow.run_action(self.tid, "advance", revision=5, from_stage="阶段6")
        self.assertIn("最终阶段", str(e.exception.detail))

    def test_advance_non_adjacent_and_stale(self):
        self.set_state(current_stage="阶段2A", revision=5,
                       done=list(STAGE_IDS[:3]), intro=True, exported=True)
        with self.assertRaises(InvalidInputError):
            stage_flow.run_action(self.tid, "advance", revision=5, from_stage="阶段0")
        with self.assertRaises(ResourceConflictError):
            stage_flow.run_action(self.tid, "advance", revision=4, from_stage="阶段0")

    def test_advance_clears_only_next_stage_invalidation_and_replays(self):
        self.set_state(
            current_stage="阶段1B", done=["阶段0", "阶段1A", "阶段1B"],
            invalidated=list(STAGE_IDS[3:]), intro=True, exported=True, revision=5,
        )
        result = stage_flow.run_action(self.tid, "advance", revision=5, from_stage="阶段1B")
        st = result["stage_state"]
        self.assertEqual(st["current_stage"], "阶段2A")
        self.assertEqual(st["done_stages"], ["阶段0", "阶段1A", "阶段1B"])
        self.assertEqual(st["invalidated_stages"], list(STAGE_IDS[4:]))
        self.assertFalse(st["intro_shown"])
        self.assertFalse(st["exported_current"])
        self.assertEqual(st["revision"], 6)
        self.assertEqual(result["next_stage"], "阶段2B")

        replay = stage_flow.run_action(self.tid, "advance", revision=999, from_stage="阶段1B")
        self.assertEqual(replay["stage_state"], st)
        self.assertEqual(self.disk()["stage_state"]["revision"], 6)


class ModifyFlowTest(StageFlowCase):
    def test_modify_deletes_later_stage_messages_and_persists(self):
        self.set_state(
            current_stage="阶段1B", done=["阶段0", "阶段1A"],
            intro=True, exported=True, revision=5,
        )
        self.add_message("assistant", "阶段0", stage="阶段0")
        self.add_message("assistant", "阶段1A", stage="阶段1A")
        self.add_message("assistant", "阶段1B", stage="阶段1B")
        self.add_message("assistant", "阶段2A", stage="阶段2A")
        result = stage_flow.run_action(self.tid, "modify", revision=5, stage="阶段1A")
        st = result["stage_state"]
        self.assertEqual(st["current_stage"], "阶段1A")
        self.assertEqual(st["done_stages"], ["阶段0", "阶段1A"])
        self.assertEqual(st["invalidated_stages"], list(STAGE_IDS[2:]))
        self.assertEqual(st["revision"], 6)
        msgs = self.disk()["messages"]
        self.assertEqual([m["content"] for m in msgs], ["阶段0", "阶段1A"])
        self.assertTrue(all("invalidated" not in m for m in msgs))

        # 幂等重放：不校验 revision、状态不变、不重复改写
        replay = stage_flow.run_action(self.tid, "modify", revision=1, stage="阶段1A")
        self.assertEqual(replay["stage_state"], st)
        self.assertEqual(self.disk()["stage_state"]["revision"], 6)

    def test_modify_deletes_invalidated_stage_requirement_docs_and_shards(self):
        self.set_state(current_stage="阶段0", intro=True, revision=1)
        self.add_message("assistant", "阶段0 内容", stage="阶段0")
        self.export(1, content="需求")
        tdir = thread_store.thread_dir(self.tid)
        fs_store.write_text(tdir / "本体_需求.yaml", "metadata: {}")

        adv = stage_flow.run_action(self.tid, "advance", revision=2, from_stage="阶段0")
        started = stage_flow.run_action(self.tid, "start", revision=adv["stage_state"]["revision"])
        self.add_message("assistant", "阶段1A 内容", stage="阶段1A")
        exported = self.export(started["stage_state"]["revision"], content="设计")
        fs_store.write_text(tdir / "本体_设计.yaml", "metadata: {}")
        adv2 = stage_flow.run_action(
            self.tid, "advance",
            revision=exported["stage_state"]["revision"], from_stage="阶段1A",
        )
        self.assertEqual(adv2["stage_state"]["current_stage"], "阶段1B")
        self.add_message("assistant", "阶段1B 内容", stage="阶段1B")

        result = stage_flow.run_action(
            self.tid, "modify", revision=adv2["stage_state"]["revision"], stage="阶段0",
        )
        self.assertEqual(result["stage_state"]["current_stage"], "阶段0")

        disk = self.disk()
        self.assertEqual([m["content"] for m in disk["messages"]], ["阶段0 内容"])
        self.assertEqual(disk["stage_exports"], {"本体_需求.md": "阶段0"})
        self.assertTrue((tdir / "本体_需求.md").exists())
        self.assertTrue((tdir / "本体_需求.yaml").exists())
        self.assertFalse((tdir / "本体_设计.md").exists())
        self.assertFalse((tdir / "本体_设计.yaml").exists())
        filenames = [item["filename"] for item in thread_store.list_requirements()]
        self.assertEqual(filenames, ["本体_需求.md"])

    def test_reexport_same_filename_reassigns_stage_owner(self):
        self.set_state(current_stage="阶段0", intro=True, revision=1)
        self.add_message("assistant", "阶段0", stage="阶段0")
        self.export(1, content="需求")
        adv = stage_flow.run_action(self.tid, "advance", revision=2, from_stage="阶段0")
        self.assertEqual(adv["stage_state"]["current_stage"], "阶段1A")
        started = stage_flow.run_action(self.tid, "start", revision=adv["stage_state"]["revision"])
        self.add_message("assistant", "阶段1A", stage="阶段1A")
        self.export(started["stage_state"]["revision"], content="需求")
        self.assertEqual(self.disk()["stage_exports"], {"本体_需求.md": "阶段1A"})

        rev = self.disk()["stage_state"]["revision"]
        stage_flow.run_action(self.tid, "modify", revision=rev, stage="阶段0")
        tdir = thread_store.thread_dir(self.tid)
        self.assertFalse((tdir / "本体_需求.md").exists())
        self.assertEqual(self.disk()["stage_exports"], {})
        self.assertEqual(thread_store.list_requirements(), [])

    def test_replay_modify_still_removes_leftover_later_stage_messages(self):
        self.set_state(
            current_stage="阶段1A", done=["阶段0", "阶段1A"],
            invalidated=list(STAGE_IDS[2:]), intro=False, exported=False, revision=6,
        )
        self.add_message("assistant", "后续阶段消息", stage="阶段2A")
        replay = stage_flow.run_action(self.tid, "modify", revision=0, stage="阶段1A")
        self.assertEqual(replay["stage_state"]["revision"], 6)
        self.assertEqual(self.disk()["messages"], [])

    def test_redo_into_invalidated_stage_keeps_target_stage_messages(self):
        self.set_state(
            current_stage="阶段1A", done=["阶段0", "阶段1A"],
            invalidated=list(STAGE_IDS[2:]), intro=False, exported=False, revision=6,
        )
        self.add_message("assistant", "目标阶段回复", stage="阶段1A")
        # 开始并导出目标阶段消息后推进进入失效的阶段1B
        started = stage_flow.run_action(self.tid, "start", revision=6)
        rev = started["stage_state"]["revision"]
        exported = self.export(rev, indices=[0])
        self.assertTrue(exported["stage_state"]["exported_current"])
        advanced = stage_flow.run_action(
            self.tid, "advance", revision=exported["stage_state"]["revision"], from_stage="阶段1A",
        )
        st = advanced["stage_state"]
        self.assertEqual(st["current_stage"], "阶段1B")
        self.assertEqual(st["invalidated_stages"], list(STAGE_IDS[3:]))
        msgs = self.disk()["messages"]
        self.assertEqual([m["content"] for m in msgs], ["目标阶段回复"])

    def test_modify_stage6_boundary_and_replay(self):
        st = state_of(
            "阶段6", done=list(STAGE_IDS), invalidated=[], intro=True, exported=True, revision=5,
        )
        # 通过存储直接落一份阶段6已完成（含自身）状态
        def _mutator(thread: dict):
            thread["stage_state"] = st
            return st, True

        thread_store.mutate_thread(self.tid, _mutator)
        result = stage_flow.run_action(self.tid, "modify", revision=5, stage="阶段6")
        new = result["stage_state"]
        self.assertEqual(new["current_stage"], "阶段6")
        self.assertEqual(new["invalidated_stages"], [])
        self.assertEqual(new["done_stages"], list(STAGE_IDS))
        self.assertFalse(new["intro_shown"])
        self.assertFalse(new["exported_current"])
        self.assertEqual(new["revision"], 6)
        self.assertIsNone(result["next_stage"])
        replay = stage_flow.run_action(self.tid, "modify", revision=0, stage="阶段6")
        self.assertEqual(replay["stage_state"]["revision"], 6)
        self.assertEqual(self.disk()["stage_state"]["revision"], 6)


class StorageFlowTest(StageFlowCase):
    def test_normalize_change_written_once_then_no_write(self):
        thread_store.append_messages(self.tid, [
            {"role": "user", "content": "旧问题", "timestamp": "", "id": "m1"},
            {"role": "assistant", "content": "旧回答", "timestamp": "", "id": "m2"},
            {"role": "assistant", "content": "旧失效", "timestamp": "", "id": "m3",
             "stage": "阶段0", "invalidated": True},
        ])
        raw = self.disk()
        raw.pop("stage_state")
        for msg in raw["messages"]:
            msg.pop("stage", None)
            msg.pop("invalidated", None)
            if msg["id"] == "m3":
                msg["invalidated"] = True
        thread_store.save_thread(raw)

        real_write = fs_store.write_json
        with mock.patch.object(fs_store, "write_json", side_effect=real_write) as mocked:
            data, _, _ = thread_store.load_thread(self.tid)
            self.assertEqual(mocked.call_count, 1)
        self.assertEqual(data["stage_state"], stage_state.initial_state())
        self.assertEqual([m["content"] for m in data["messages"]], ["旧问题", "旧回答"])
        self.assertEqual([m["stage"] for m in data["messages"]], ["阶段0", "阶段0"])
        self.assertTrue(all("invalidated" not in m for m in data["messages"]))
        with mock.patch.object(fs_store, "write_json", side_effect=real_write) as mocked2:
            thread_store.load_thread(self.tid)
            self.assertEqual(mocked2.call_count, 0)

    def test_mutate_thread_serializes_concurrent_updates(self):
        self.set_state(current_stage="阶段0", revision=0)

        def worker():
            def _mutator(thread: dict):
                current = thread["stage_state"]["revision"]
                time.sleep(0.02)
                thread["stage_state"]["revision"] = current + 1
                return None, True

            thread_store.mutate_thread(self.tid, _mutator)

        threads = [threading.Thread(target=worker) for _ in range(2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(self.disk()["stage_state"]["revision"], 2)

    def test_mutate_thread_exception_does_not_write(self):
        self.set_state(current_stage="阶段0", revision=3)

        def _mutator(thread: dict):
            thread["stage_state"]["revision"] = 99
            raise RuntimeError("boom")

        with self.assertRaises(RuntimeError):
            thread_store.mutate_thread(self.tid, _mutator)
        self.assertEqual(self.disk()["stage_state"]["revision"], 3)

    def test_busy_blocks_stage_and_releases_after_end(self):
        self.set_state(current_stage="阶段0", intro=False, revision=1)
        stage_flow.begin_chat(self.tid)
        try:
            with self.assertRaises(ResourceConflictError):
                stage_flow.run_action(self.tid, "start", revision=1)
            with self.assertRaises(ResourceConflictError):
                stage_flow.begin_chat(self.tid)
        finally:
            stage_flow.end_chat(self.tid)
        result = stage_flow.run_action(self.tid, "start", revision=1)
        self.assertTrue(result["stage_state"]["intro_shown"])


if __name__ == "__main__":
    unittest.main()
