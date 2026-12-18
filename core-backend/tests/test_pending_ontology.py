"""新建本体「待构建工作区」初始化与首个版本自动激活契约。

覆盖需求表：
- 新建本体不创建初始版本、不创建空 ontology.yaml，仅保留 meta.json 注册信息；
- 待构建本体对外状态 has_version=False / active_version=null / deployed_version=""；
- 待构建本体出现在清单中但不属于可读写的线上本体（明细接口 404）；
- 首个线程版本为 v1.0，构建链路（对话/分片/合并）按注册身份工作；
- 首个完整版本合并后自动激活并解锁（无需再手动部署），后续版本合并保持当前生效版本，
  切换版本仍需手动部署；
- 已有旧布局本体（meta.json 无 active_version 键）行为不变。

运行：
    cd core-backend && python -m pytest tests/test_pending_ontology.py -q
"""

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient  # noqa: E402

from main import app  # noqa: E402
from repositories import fs_store  # noqa: E402
from services import thread_store  # noqa: E402

SCENARIO = "仓储"
ONTOLOGY = "新本体"


class PendingCase(unittest.TestCase):
    """本体市场与线程目录都指向临时目录，不触碰真实 .data。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.market = root / "market"
        self.threads = root / "threads"
        fs_store.ensure_dir(self.threads)

        for patcher in (
            mock.patch("services.ONTO_MARKET_DIR", self.market),
            mock.patch("repositories.metadata.ONTO_MARKET_DIR", self.market),
            mock.patch("services.thread_store.DEMAND_THREADS_DIR", self.threads),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

        self.client = TestClient(app, raise_server_exceptions=False)
        created = self.client.post("/api/scenarios", json={"name": SCENARIO})
        self.assertEqual(created.status_code, 201, created.text)
        self.scenario_id = created.json()["id"]

    # ─── 工具 ──────────────────────────────────────────────────────────────

    def create_ontology(self, name: str = ONTOLOGY) -> dict:
        response = self.client.post("/api/ontologies", json={
            "scenario_id": self.scenario_id, "name": name, "description": "待构建测试", "creator": "测试",
        })
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def ontology_dir(self, name: str = ONTOLOGY) -> Path:
        return self.market / SCENARIO / name

    def create_thread(self, ontology_name: str = ONTOLOGY) -> dict:
        response = self.client.post("/api/threads", json={
            "title": "新对话", "scenario_name": SCENARIO, "ontology_name": ontology_name,
        })
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def add_shard(self, thread_id: str, filename: str, concepts: list[dict]) -> None:
        thread_store.write_requirement_md(thread_id, f"{filename}.md", "# 需求\n")
        thread_store.write_generated_yaml(thread_id, f"{filename}.yaml", {
            "metadata": {"source_file": f"{filename}.md", "source_thread": "新对话"},
            "concepts": concepts,
        })

    @staticmethod
    def concept(name: str, title: str) -> dict:
        return {"name": name, "title": title, "attributes": []}


class PendingCreateTest(PendingCase):
    """新建本体：仅注册、不落版本/空 YAML、对外状态待构建。"""

    def test_create_creates_only_registration_meta(self):
        onto = self.create_ontology()
        self.assertIsNone(onto["active_version"])
        self.assertFalse(onto["has_version"])
        self.assertEqual(onto["deployed_version"], "")

        target = self.ontology_dir()
        self.assertTrue((target / "meta.json").is_file())
        self.assertFalse((target / "ontology.yaml").exists())
        self.assertFalse((target / "versions").exists())
        meta = fs_store.read_json(target / "meta.json")
        self.assertIsNone(meta["active_version"])
        self.assertEqual(meta["name"], ONTOLOGY)

    def test_pending_lists_show_status_without_creating_files(self):
        onto = self.create_ontology()
        oid = onto["id"]

        single = self.client.get(f"/api/ontologies/{oid}")
        self.assertEqual(single.status_code, 200, single.text)
        self.assertFalse(single.json()["has_version"])
        self.assertIsNone(single.json()["active_version"])
        self.assertEqual(single.json()["deployed_version"], "")
        self.assertEqual(single.json()["scenario_name"], SCENARIO)

        by_scenario = self.client.get(f"/api/ontologies/by-scenario/{self.scenario_id}")
        self.assertEqual(by_scenario.status_code, 200, by_scenario.text)
        rows = by_scenario.json()
        self.assertEqual([r["id"] for r in rows], [oid])
        self.assertFalse(rows[0]["has_version"])
        self.assertIsNone(rows[0]["active_version"])

        every = self.client.get("/api/ontologies").json()
        self.assertIn(oid, [r["id"] for r in every])

        # 清单读取不得产生任何写盘副作用
        target = self.ontology_dir()
        files = sorted(p.relative_to(target).as_posix() for p in target.rglob("*"))
        self.assertEqual(files, ["meta.json"])
        self.assertTrue(target.is_dir())

    def test_pending_cannot_access_ontology_data_or_deploy_files(self):
        onto = self.create_ontology()
        oid = onto["id"]

        self.assertEqual(self.client.get(f"/api/ontologies/{oid}/data").status_code, 404)
        versions = self.client.get(f"/api/ontologies/{oid}/deploy/versions")
        self.assertEqual(versions.status_code, 200, versions.text)
        self.assertEqual(versions.json(), {"versions": []})
        deployed = self.client.get(f"/api/ontologies/{oid}/deploy/deployed-version")
        self.assertEqual(deployed.status_code, 200, deployed.text)
        self.assertEqual(deployed.json(), {"deployed_version": ""})

    def test_first_thread_version_is_v1_0_and_uses_registry_identity(self):
        onto = self.create_ontology()
        oid = onto["id"]

        preview = self.client.get("/api/threads/next-version", params={"scenario": SCENARIO, "ontology": ONTOLOGY})
        self.assertEqual(preview.status_code, 200, preview.text)
        self.assertEqual(preview.json(), {"version": "v1.0"})

        thread = self.create_thread()
        self.assertEqual(thread["version"], "v1.0")
        self.assertEqual(thread["scenario_id"], self.scenario_id)
        self.assertEqual(thread["ontology_id"], oid)

    def test_duplicate_pending_name_and_rename_and_delete(self):
        onto = self.create_ontology()
        oid = onto["id"]

        duplicate = self.client.post("/api/ontologies", json={"scenario_id": self.scenario_id, "name": ONTOLOGY})
        self.assertEqual(duplicate.status_code, 400, duplicate.text)
        self.assertIn("已存在", duplicate.json()["message"])

        # 场景下存在待构建本体时同样不允许删除场景
        blocked = self.client.delete(f"/api/scenarios/{self.scenario_id}")
        self.assertEqual(blocked.status_code, 400, blocked.text)

        renamed = self.client.put(f"/api/ontologies/{oid}", json={"name": "改名本体"})
        self.assertEqual(renamed.status_code, 200, renamed.text)
        self.assertEqual(renamed.json()["name"], "改名本体")
        self.assertFalse(self.ontology_dir().exists())
        self.assertTrue((self.ontology_dir("改名本体") / "meta.json").is_file())
        after = self.client.get(f"/api/ontologies/{oid}")
        self.assertEqual(after.status_code, 200, after.text)
        self.assertEqual(after.json()["name"], "改名本体")
        self.assertFalse(after.json()["has_version"])

        deleted = self.client.delete(f"/api/ontologies/{oid}")
        self.assertEqual(deleted.status_code, 200, deleted.text)
        self.assertEqual(self.client.get(f"/api/ontologies/{oid}").status_code, 404)


class FirstMergeActivationTest(PendingCase):
    """首个完整版本合并自动激活，后续版本保持当前生效版本，切换需手动部署。"""

    def test_first_merge_auto_activates_and_unlocks(self):
        onto = self.create_ontology()
        oid = onto["id"]
        thread = self.create_thread()
        self.add_shard(thread["id"], "采购", [self.concept("Order", "订单")])

        response = self.client.post(f"/api/ontologies/{oid}/deploy/save-version", json={"version": "v1.0"})
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertTrue(body["activated"])
        self.assertIn("首个版本已自动激活", body["message"])
        self.assertEqual(body["stats"]["concepts"], 1)

        detail = self.client.get(f"/api/ontologies/{oid}").json()
        self.assertEqual(detail["active_version"], "v1.0")
        self.assertTrue(detail["has_version"])
        self.assertEqual(detail["deployed_version"], "v1.0")

        # 解锁后的明细接口立即可读（版本目录布局，根目录不复制文件）
        data = self.client.get(f"/api/ontologies/{oid}/data")
        self.assertEqual(data.status_code, 200, data.text)
        self.assertEqual([c["name"] for c in data.json()["concepts"]], ["Order"])
        self.assertEqual(self.client.get(f"/api/ontologies/{oid}/functions").status_code, 200)
        target = self.ontology_dir()
        self.assertFalse((target / "ontology.yaml").exists())
        self.assertTrue((target / "versions" / "v1.0" / "ontology.yaml").is_file())

        versions = self.client.get(f"/api/ontologies/{oid}/deploy/versions").json()["versions"]
        self.assertEqual([v["version"] for v in versions], ["v1.0"])
        self.assertTrue(versions[0]["health"]["exists"])
        self.assertFalse(versions[0]["health"]["stale"])

    def test_first_merge_rejects_empty_ontology_and_stays_pending(self):
        onto = self.create_ontology()
        oid = onto["id"]
        thread = self.create_thread()
        self.add_shard(thread["id"], "空需求", [])

        response = self.client.post(f"/api/ontologies/{oid}/deploy/save-version", json={"version": "v1.0"})
        self.assertEqual(response.status_code, 400, response.text)
        self.assertIn("首个版本不能是空本体", response.json()["message"])

        detail = self.client.get(f"/api/ontologies/{oid}").json()
        self.assertFalse(detail["has_version"])
        self.assertIsNone(detail["active_version"])
        self.assertFalse((self.ontology_dir() / "versions").exists())

    def test_second_merge_keeps_active_version_and_manual_deploy_switches(self):
        onto = self.create_ontology()
        oid = onto["id"]
        first = self.create_thread()
        self.add_shard(first["id"], "采购", [self.concept("Order", "订单")])
        self.assertEqual(
            self.client.post(f"/api/ontologies/{oid}/deploy/save-version", json={"version": "v1.0"}).status_code, 200)

        second = self.create_thread()
        self.assertEqual(second["version"], "v1.1")
        self.add_shard(second["id"], "采购2", [
            self.concept("Order", "订单"), self.concept("Item", "条目"),
        ])
        merged = self.client.post(f"/api/ontologies/{oid}/deploy/save-version", json={"version": "v1.1"})
        self.assertEqual(merged.status_code, 200, merged.text)
        self.assertFalse(merged.json()["activated"])
        self.assertNotIn("自动激活", merged.json()["message"])

        # 后续版本合并后仍保持当前生效版本
        detail = self.client.get(f"/api/ontologies/{oid}").json()
        self.assertEqual(detail["active_version"], "v1.0")
        self.assertEqual(detail["deployed_version"], "v1.0")
        data = self.client.get(f"/api/ontologies/{oid}/data").json()
        self.assertEqual([c["name"] for c in data["concepts"]], ["Order"])
        deployed_now = self.client.get(f"/api/ontologies/{oid}/deploy/deployed-version").json()
        self.assertEqual(deployed_now, {"deployed_version": "v1.0"})

        versions = self.client.get(f"/api/ontologies/{oid}/deploy/versions").json()["versions"]
        self.assertEqual([v["version"] for v in versions], ["v1.1", "v1.0"])

        # 手动部署才切换生效版本
        switched = self.client.post(f"/api/ontologies/{oid}/deploy/deploy", json={"version": "v1.1"})
        self.assertEqual(switched.status_code, 200, switched.text)
        detail = self.client.get(f"/api/ontologies/{oid}").json()
        self.assertEqual(detail["active_version"], "v1.1")
        self.assertEqual(detail["deployed_version"], "v1.1")
        data = self.client.get(f"/api/ontologies/{oid}/data").json()
        self.assertEqual([c["name"] for c in data["concepts"]], ["Order", "Item"])


class ExistingOntologyUntouchedTest(PendingCase):
    """存量旧布局本体（meta.json 无 active_version 键）行为不得被改动。"""

    def test_legacy_ontology_listing_and_data_unchanged(self):
        oid = "9"
        target = self.ontology_dir("旧本体")
        now = "2026-01-01T00:00:00+00:00"
        fs_store.write_json(target / "meta.json", {
            "id": oid, "scenario_id": self.scenario_id, "name": "旧本体",
            "description": "旧布局", "creator": "旧", "created_at": now, "updated_at": now,
        })
        fs_store.write_yaml(target / "ontology.yaml", {
            "metadata": {
                "scenario_name": SCENARIO, "scenario_id": self.scenario_id,
                "ontology_name": "旧本体", "ontology_id": oid, "deployed_version": "v0.9",
            },
            "concepts": [self.concept("Legacy", "旧概念")],
        })

        detail = self.client.get(f"/api/ontologies/{oid}")
        self.assertEqual(detail.status_code, 200, detail.text)
        self.assertTrue(detail.json()["has_version"])
        self.assertEqual(detail.json()["deployed_version"], "v0.9")
        self.assertNotIn("active_version", detail.json())

        data = self.client.get(f"/api/ontologies/{oid}/data")
        self.assertEqual(data.status_code, 200, data.text)
        self.assertEqual([c["name"] for c in data.json()["concepts"]], ["Legacy"])

        # 新建待构建本体不会重写旧本体任何文件
        before = {p: p.read_bytes() for p in target.rglob("*") if p.is_file()}
        created = self.create_ontology()
        oid_new = created["id"]
        self.assertNotEqual(oid_new, oid)
        after = {p: p.read_bytes() for p in target.rglob("*") if p.is_file()}
        self.assertEqual(before, after)

    def test_pending_ontology_is_noop_for_version_migration(self):
        from migrate_versions import migrate

        onto = self.create_ontology()
        target = self.ontology_dir()
        self.assertFalse(migrate(target))
        meta = fs_store.read_json(target / "meta.json")
        self.assertIsNone(meta["active_version"])
        self.assertFalse((target / "versions").exists())
        self.assertEqual(self.client.get(f"/api/ontologies/{onto['id']}").json()["has_version"], False)


if __name__ == "__main__":
    unittest.main()
