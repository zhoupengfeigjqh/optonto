"""本体版本存档 / 部署 / 备份的语义分离与原子性测试。

锁住三条约束：

1. 部署前备份写到 ``_backups/``，**绝不**改写 ``ontology_versions/{version}/``
   （旧实现备份进存档目录，部署 1.3 会把「已发布的 1.2」改成部署瞬间的现状）；
2. 部署把「三个文件 + deployed_version」作为一批落地，不留临时目录；
3. 版本存档写入不留半成品目录（否则 ``version_exists`` 判 false 后被反复覆盖）。

运行：
    cd core-backend && .venv/Scripts/python.exe -m pytest tests/test_ontology_release_atomic.py -q
"""

import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from repositories import fs_store  # noqa: E402
from schemas import ConceptItem, OntologyData  # noqa: E402
from services import (  # noqa: E402
    backup_deploy_to_version,
    copy_ontology_to_deploy,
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
            mock.patch("repositories.metadata.registry_ids", return_value=("1", "2")),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    # ─── 工具 ──────────────────────────────────────────────────────────────

    def deploy_dir(self) -> Path:
        return get_ontology_dir(SC, ON)

    def version_dir(self, version: str) -> Path:
        return self.deploy_dir() / "ontology_versions" / version

    def concepts_of(self, directory: Path) -> list[str]:
        raw = fs_store.read_yaml(directory / "ontology.yaml") or {}
        return [c["name"] for c in (raw.get("concepts") or [])]

    def deployed_meta(self) -> dict:
        raw = fs_store.read_yaml(self.deploy_dir() / "ontology.yaml") or {}
        return raw.get("metadata") or {}


class BackupSeparationTest(ReleaseCase):
    def test_backup_never_writes_into_version_archive(self):
        save_ontology_version(SC, ON, "1.0", ontology(["订单"]))
        archive_before = (self.version_dir("1.0") / "ontology.yaml").read_text(encoding="utf-8")

        # 线上内容与存档不同（模拟部署之后又被改过）
        fs_store.ensure_dir(self.deploy_dir())
        fs_store.write_yaml(self.deploy_dir() / "ontology.yaml", {"concepts": [{"name": "线上改动"}]})

        backup_dir = backup_deploy_to_version(SC, ON, "1.0")

        self.assertIsNotNone(backup_dir)
        self.assertEqual(backup_dir.parent.name, "_backups")
        self.assertEqual(self.concepts_of(backup_dir), ["线上改动"])
        # 存档一字未变
        self.assertEqual(
            (self.version_dir("1.0") / "ontology.yaml").read_text(encoding="utf-8"),
            archive_before,
        )

    def test_each_backup_gets_its_own_directory(self):
        fs_store.ensure_dir(self.deploy_dir())
        fs_store.write_yaml(self.deploy_dir() / "ontology.yaml", {"concepts": [{"name": "订单"}]})

        first = backup_deploy_to_version(SC, ON, "1.0")
        second = backup_deploy_to_version(SC, ON, "1.0")

        self.assertNotEqual(first, second)
        backups = [d for d in (self.deploy_dir() / "_backups").iterdir() if d.is_dir()]
        self.assertEqual(len(backups), 2)

    def test_empty_version_returns_none(self):
        self.assertIsNone(backup_deploy_to_version(SC, ON, ""))


class DeployAtomicityTest(ReleaseCase):
    def test_deploy_writes_deployed_version_and_leaves_no_staging(self):
        save_ontology_version(SC, ON, "1.1", ontology(["订单", "货品"]))
        copy_ontology_to_deploy(SC, ON, "1.1")

        self.assertEqual(self.deployed_meta()["deployed_version"], "1.1")
        self.assertEqual(self.concepts_of(self.deploy_dir()), ["订单", "货品"])
        leftovers = [p.name for p in self.deploy_dir().iterdir() if p.name.startswith(".staging")]
        self.assertEqual(leftovers, [])

    def test_deploy_stamps_identity_from_registry(self):
        save_ontology_version(SC, ON, "1.1", ontology(["订单"]))
        copy_ontology_to_deploy(SC, ON, "1.1")

        meta = self.deployed_meta()
        self.assertEqual(meta["scenario_name"], SC)
        self.assertEqual(meta["ontology_name"], ON)
        self.assertEqual(meta["scenario_id"], "1")
        self.assertEqual(meta["ontology_id"], "2")

    def test_deploy_does_not_relabel_archive(self):
        save_ontology_version(SC, ON, "1.0", ontology(["订单"]))
        copy_ontology_to_deploy(SC, ON, "1.0")

        save_ontology_version(SC, ON, "1.1", ontology(["货品"]))
        copy_ontology_to_deploy(SC, ON, "1.1")

        # 1.0 的内容与元数据都还是发布时的样子
        self.assertEqual(self.concepts_of(self.version_dir("1.0")), ["订单"])
        archive_meta = (fs_store.read_yaml(self.version_dir("1.0") / "ontology.yaml") or {}).get("metadata") or {}
        self.assertNotEqual(archive_meta.get("deployed_version"), "1.1")

    def test_deploy_missing_version_raises(self):
        with self.assertRaises(FileNotFoundError):
            copy_ontology_to_deploy(SC, ON, "9.9")


class DeployWithoutRegistryIdentityTest(ReleaseCase):
    def test_missing_registry_id_keeps_archived_identity(self):
        save_ontology_version(SC, ON, "1.0", ontology(["订单"]))

        with mock.patch("repositories.metadata.registry_ids", return_value=(None, None)):
            copy_ontology_to_deploy(SC, ON, "1.0")

        meta = self.deployed_meta()
        # 身份保留存档里的值，不能写 null（否则本体从清单/路由里消失）
        self.assertEqual(meta["ontology_id"], "2")
        self.assertEqual(meta["scenario_id"], "1")
        self.assertEqual(meta["deployed_version"], "1.0")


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
