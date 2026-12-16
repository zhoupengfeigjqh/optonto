"""版本切换、文件原子性和对话编号。"""

import asyncio
import os
import sys
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from errors import InvalidInputError
from routers import deploy
from repositories import fs_store  # noqa: E402
from schemas import ConceptItem, OntologyData  # noqa: E402
from services import (  # noqa: E402
    save_ontology_data, load_ontology_data,
    get_ontology_dir,
    save_ontology_version,
    version_exists,
    version_health,
)

SC = "订单场景"
ON = "订单排程"
VERSION_FILES = ("ontology.yaml", "securities.yaml", "data_engines.yaml")


def ontology(concepts: list[str], metadata: dict | None = None) -> OntologyData:
    data = OntologyData(concepts=[ConceptItem(name=c, title=c) for c in concepts])
    if metadata:
        data.metadata = metadata
    return data


class ReleaseCase(unittest.TestCase):
    """本体市场目录指向临时目录，注册表 id 打桩。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

        for patcher in (
            mock.patch("services.ONTO_MARKET_DIR", self.root),
            mock.patch("repositories.metadata.ONTO_MARKET_DIR", self.root),
            mock.patch("repositories.metadata.registry_ids", return_value=("1", "2")),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    # ─── 工具 ──────────────────────────────────────────────────────────────

    def deploy_dir(self) -> Path:
        return self.root / SC / ON

    def version_dir(self, version: str) -> Path:
        return self.deploy_dir() / "versions" / version

    def concepts_of(self, directory: Path) -> list[str]:
        raw = fs_store.read_yaml(directory / "ontology.yaml") or {}
        return [c["name"] for c in (raw.get("concepts") or [])]

    def deployed_meta(self) -> dict:
        raw = fs_store.read_yaml(self.deploy_dir() / "ontology.yaml") or {}
        return raw.get("metadata") or {}


class VersionSwitchTest(ReleaseCase):
    def setUp(self):
        super().setUp()
        fs_store.write_json(self.deploy_dir() / "meta.json", {"active_version": "v1.0", "id": "2"})

    def test_migration_preserves_live_edits_and_original_archive(self):
        from migrate_versions import migrate_market
        root = self.deploy_dir()
        fs_store.write_json(root / "meta.json", {"id": "2"})
        fs_store.write_yaml(root / "ontology.yaml", {
            "metadata": {"deployed_version": "v1.1"}, "concepts": [{"name": "edited"}]})
        fs_store.write_yaml(root / "ontology_versions/v1.1/ontology.yaml", {"concepts": []})
        fs_store.write_text(root / "functions/check.py", "old")
        self.assertEqual(migrate_market(self.root), 1)
        self.assertEqual(migrate_market(self.root), 0)
        self.assertEqual(load_ontology_data(SC, ON).concepts[0].name, "edited")
        self.assertTrue((self.version_dir("v1.1") / "functions/check.py").exists())
        self.assertTrue(list(root.glob(".before-versions-*/ontology_versions/v1.1/ontology.yaml")))

    def test_skills_follow_active_version_without_copying(self):
        from migrate_versions import migrate_market
        from services import skill_store
        save_ontology_data(SC, ON, ontology(["old"]))
        save_ontology_version(SC, ON, "v1.1", ontology(["new"]))
        legacy = self.deploy_dir() / "skills/check/SKILL.md"
        fs_store.write_text(legacy, "old")
        self.assertEqual(migrate_market(self.root), 1)
        self.assertEqual(migrate_market(self.root), 0)
        self.assertFalse(legacy.exists())
        self.assertEqual(skill_store.read_skill_md(SC, ON, "check"), "old")
        deploy._publish(SC, ON, "v1.1")
        self.assertEqual(skill_store.list_skills(SC, ON), [])
        skill_store.write_skill_md(SC, ON, "check", "new")
        deploy._publish(SC, ON, "v1.0")
        self.assertEqual(skill_store.read_skill_md(SC, ON, "check"), "old")
        skill_store.delete_skill(SC, ON, "check")
        deploy._publish(SC, ON, "v1.1")
        self.assertEqual(skill_store.read_skill_md(SC, ON, "check"), "new")
        fs_store.write_text(legacy, "conflict")
        with self.assertRaisesRegex(RuntimeError, "冲突"):
            migrate_market(self.root)
        self.assertEqual(skill_store.read_skill_md(SC, ON, "check"), "new")
        self.assertEqual(legacy.read_text(), "conflict")

    def test_switch_only_changes_pointer(self):
        save_ontology_data(SC, ON, ontology(["人工修改"]))
        save_ontology_version(SC, ON, "v1.1", ontology(["新版"]))
        code = get_ontology_dir(SC, ON) / "functions" / "check.py"
        code.write_text("old")
        paths = [self.version_dir(v) / f for v in ("v1.0", "v1.1") for f in VERSION_FILES]
        before = [p.stat().st_mtime_ns for p in paths]
        with mock.patch.object(fs_store, "copy_file", side_effect=AssertionError):
            deploy._publish(SC, ON, "v1.1")
            self.assertEqual(load_ontology_data(SC, ON).concepts[0].name, "新版")
            self.assertFalse((get_ontology_dir(SC, ON) / "functions" / "check.py").exists())
            deploy._publish(SC, ON, "v1.0")
        self.assertEqual(load_ontology_data(SC, ON).concepts[0].name, "人工修改")
        self.assertEqual(before, [p.stat().st_mtime_ns for p in paths])
        self.assertFalse((self.deploy_dir() / "_backups").exists())
        self.assertFalse((self.deploy_dir() / "ontology.yaml").exists())

    def test_pointer_write_failure_preserves_current(self):
        save_ontology_data(SC, ON, ontology(["old"]))
        save_ontology_version(SC, ON, "v1.1", ontology(["next"]))
        with mock.patch.object(fs_store, "write_json", side_effect=OSError), self.assertRaises(OSError):
            deploy._publish(SC, ON, "v1.1")
        self.assertEqual(get_ontology_dir(SC, ON), self.version_dir("v1.0"))
        with self.assertRaises(InvalidInputError):
            deploy._publish(SC, ON, "../outside")

    def test_thread_numbers_are_numeric_and_serialized(self):
        from concurrent.futures import ThreadPoolExecutor
        from services import thread_store
        save_ontology_version(SC, ON, "v1.9", ontology([]))
        with mock.patch.object(thread_store, "DEMAND_THREADS_DIR", self.root / "threads"):
            self.assertEqual(thread_store.next_thread_version(SC, ON), "v1.10")
            def create(_):
                return thread_store.create_versioned_thread(title="new", scenario_name=SC, ontology_name=ON)["version"]
            with ThreadPoolExecutor(3) as pool:
                self.assertEqual(set(pool.map(create, range(3))), {"v1.10", "v1.11", "v1.12"})
            self.assertEqual(thread_store.next_thread_version(SC, ON), "v1.13")

    def test_worker_exit_releases_lock_and_next_read_recovers(self):
        from services import load_ontology_data
        save_ontology_version(SC, ON, "1", ontology(["old"]))
        save_ontology_version(SC, ON, "2", ontology(["new"]))
        save_ontology_data(SC, ON, ontology(["old"]))
        root = get_ontology_dir(SC, ON)
        fs_store.write_yaml(root / "data_engines.yaml", {"data_engines": [], "tag": "original"})
        before = [(root / f).read_bytes() for f in VERSION_FILES]
        worker = """
import os, sys
from pathlib import Path
import services
from repositories import fs_store
services.ONTO_MARKET_DIR = Path(sys.argv[1])
replace = fs_store.replace_file
def stop(src, dst):
    if dst.name == "ontology.yaml":
        os._exit(73)
    return replace(src, dst)
fs_store.replace_file = stop
services.save_ontology_data(sys.argv[2], sys.argv[3], services.OntologyData())
"""
        proc = subprocess.run([sys.executable, "-B", "-c", worker, str(self.root), SC, ON],
                              cwd=Path(__file__).resolve().parents[1], timeout=30)
        self.assertEqual(proc.returncode, 73)
        self.assertNotEqual((root / "data_engines.yaml").read_bytes(), before[2])
        self.assertEqual(load_ontology_data(SC, ON).metadata["deployed_version"], "v1.0")
        self.assertEqual([(root / f).read_bytes() for f in VERSION_FILES], before)


class VersionHealthTest(ReleaseCase):
    """存档健康检查：识别「三个文件来自不同批次」的拼接存档。"""

    def test_fresh_archive_is_healthy(self):
        save_ontology_version(SC, ON, "1.0", ontology(["订单"]))

        health = version_health(SC, ON, "1.0")
        self.assertTrue(health["exists"])
        self.assertFalse(health["stale"])
        self.assertEqual(health["reason"], "")

    def test_mixed_mtime_is_reported_stale(self):
        save_ontology_version(SC, ON, "1.0", ontology(["订单"]))
        vdir = self.version_dir("1.0")
        # 把 securities.yaml 的写入时间拨回一小时，模拟「旧部署备份只覆盖了单个文件」
        old = time.time() - 3600
        os.utime(vdir / "securities.yaml", (old, old))

        health = version_health(SC, ON, "1.0")
        self.assertTrue(health["exists"])
        self.assertTrue(health["stale"])
        self.assertGreater(health["spread_seconds"], 120)
        self.assertIn("写入时间", health["reason"])

    def test_stale_release_is_rejected_before_switch(self):
        save_ontology_version(SC, ON, "1", ontology(["order"]))
        old = time.time() - 3600
        os.utime(self.version_dir("1") / "securities.yaml", (old, old))
        with mock.patch.object(deploy, "get_ontology_names", mock.AsyncMock(return_value=(SC, ON))), \
                mock.patch.object(deploy, "activate_version") as switch:
            with self.assertRaisesRegex(InvalidInputError, "存档不一致"):
                asyncio.run(deploy.deploy_ontology("id", {"version": "1"}))
            switch.assert_not_called()

    def test_missing_file_is_not_existing(self):
        vdir = fs_store.ensure_dir(self.version_dir("2.0"))
        fs_store.write_yaml(vdir / "ontology.yaml", {"concepts": []})

        health = version_health(SC, ON, "2.0")
        self.assertFalse(health["exists"])
        self.assertTrue(health["stale"])
        self.assertIn("缺少文件", health["reason"])


class VersionArchiveTest(ReleaseCase):
    def test_save_version_leaves_full_set_and_no_staging(self):
        save_ontology_version(SC, ON, "2.0", ontology(["订单"]))
        vdir = self.version_dir("2.0")

        self.assertTrue(version_exists(SC, ON, "2.0"))
        self.assertFalse((vdir / ".staging").exists())
        for fname in VERSION_FILES:
            self.assertTrue((vdir / fname).exists(), fname)

    def test_partial_archive_is_not_reported_as_existing(self):
        vdir = fs_store.ensure_dir(self.version_dir("3.0"))
        fs_store.write_yaml(vdir / "ontology.yaml", {"concepts": []})

        self.assertFalse(version_exists(SC, ON, "3.0"))


if __name__ == "__main__":
    unittest.main()
