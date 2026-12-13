"""本体文件契约测试（core 端）—— 镜像 specs/contracts/ontology-yaml.md 用例表（O1-O5 / T1-T7）。

与 agent-backend/src/services/ontology-gateway.test.ts 是同一组用例的双端镜像：
改读取规则必须先改契约文档，再同步两侧用例。

stdlib unittest 零依赖（core-backend 未接 pytest）：
    python -m unittest tests.test_ontology_files_contract -v
"""

import sys
import tempfile
import unittest
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import services  # noqa: E402
from schemas import BehaviorItem, DataEngineItem  # noqa: E402

SC = "SC"
ON = "ON"


def mcp_engine(behavior: str, tool: str) -> dict:
    """MCP 型引擎夹具：引擎唯一形态为 MCP（url/method 属已删除的 HTTP 型，2026-10-31 移除）。"""
    return {
        "name": f"e-{behavior}-{tool}",
        "behavior_name": behavior,
        "target": {"server_url": "http://x/mcp", "tool_name": tool},
    }


class ContractCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.onto_dir = Path(self._tmp.name) / SC / ON
        self.onto_dir.mkdir(parents=True)
        # services 模块级 ONTO_MARKET_DIR 指向临时目录（测试后还原）
        self._orig = services.ONTO_MARKET_DIR
        services.ONTO_MARKET_DIR = Path(self._tmp.name)
        self.addCleanup(setattr, services, "ONTO_MARKET_DIR", self._orig)

    def write_ontology(self, behaviors: list, data_engines: list | None = None, securities: list | None = None) -> None:
        doc: dict = {"behaviors": behaviors}
        if data_engines is not None:
            doc["data_engines"] = data_engines
        if securities is not None:
            doc["securities"] = securities
        (self.onto_dir / "ontology.yaml").write_text(yaml.safe_dump(doc, allow_unicode=True), encoding="utf-8")

    def write_overlay(self, filename: str, key: str, items: list, wrap: bool) -> None:
        doc = {key: items} if wrap else items
        (self.onto_dir / filename).write_text(yaml.safe_dump(doc, allow_unicode=True), encoding="utf-8")

    def load(self):
        return services._load_ontology_data_uncached(SC, ON)

    def resolve(self, behavior: BehaviorItem, engines: list[DataEngineItem]) -> str:
        # engines 不再参与推导（签名即证明）：保留形参仅为不改动 T1-T4 的调用形态
        return services._resolve_op_type(behavior)


class TestOverlay(ContractCase):
    """契约 §2 Overlay 回退"""

    def test_O1_独立文件覆盖旧段_engines(self) -> None:
        self.write_ontology([{"name": "B1"}], data_engines=[mcp_engine("B1", "query_a")])
        self.write_overlay("data_engines.yaml", "data_engines", [mcp_engine("B1", "query_b")], wrap=True)
        data = self.load()
        self.assertEqual(data.data_engines[0].target.tool_name, "query_b")

    def test_O2_独立文件缺失回退旧段(self) -> None:
        self.write_ontology([{"name": "B1"}], data_engines=[mcp_engine("B1", "query_b")])
        data = self.load()
        self.assertEqual(len(data.data_engines), 1)
        self.assertEqual(data.data_engines[0].target.tool_name, "query_b")

    def test_O3_独立文件覆盖旧段_securities(self) -> None:
        self.write_ontology(
            [{"name": "B1"}],
            securities=[{"action_name": "B1", "scope": ["disable"], "confirm": True}],
        )
        self.write_overlay("securities.yaml", "securities",
                           [{"action_name": "B1", "scope": ["everyone"], "confirm": True}], wrap=True)
        data = self.load()
        self.assertEqual(data.securities[0].scope, ["everyone"])

    def test_O4_裸列表形态等价接受(self) -> None:
        self.write_ontology([{"name": "B1"}])
        self.write_overlay("data_engines.yaml", "data_engines", [mcp_engine("B1", "query_b")], wrap=False)
        data = self.load()
        self.assertEqual(len(data.data_engines), 1)

    def test_O5_映射包裹形态等价接受(self) -> None:
        self.write_ontology([{"name": "B1"}])
        self.write_overlay("data_engines.yaml", "data_engines", [mcp_engine("B1", "query_b")], wrap=True)
        data = self.load()
        self.assertEqual(len(data.data_engines), 1)


class TestFieldMigration(ContractCase):
    """契约 §6 字段契约与旧格式迁移（spec 003）

    镜像 agent-backend/src/services/ontology-gateway.test.ts 的 M1-M5。
    """

    def write_sections(self, concepts: list | None = None, behaviors: list | None = None,
                       rules: list | None = None) -> None:
        doc: dict = {}
        if concepts is not None:
            doc["concepts"] = concepts
        if behaviors is not None:
            doc["behaviors"] = behaviors
        if rules is not None:
            doc["rules"] = rules
        (self.onto_dir / "ontology.yaml").write_text(yaml.safe_dump(doc, allow_unicode=True), encoding="utf-8")

    def test_M1_行为旧数组迁移为标量(self) -> None:
        self.write_sections(
            concepts=[{"name": "C1", "attributes": [{"name": "a", "type": "string"}]}],
            behaviors=[{"name": "B1", "related_concepts": ["C1"]}],
        )
        self.assertEqual(self.load().behaviors[0].related_concept, "C1")

    def test_M2_新标量优先旧数组忽略(self) -> None:
        self.write_sections(behaviors=[{"name": "B1", "concept": "New", "related_concepts": ["Old"]}])
        self.assertEqual(self.load().behaviors[0].related_concept, "New")

    def test_M3_规则旧数组迁移为标量(self) -> None:
        self.write_sections(
            behaviors=[{"name": "B1", "op_type": "command", "concept": "C1"}],
            rules=[{"name": "R1", "position": "前置", "related_behaviors": ["B1"], "related_functions": ["f1"]}],
        )
        r = self.load().rules[0]
        self.assertEqual(r.behavior, "B1")
        self.assertEqual(r.related_functions, ["f1"])

    def test_M4_规则新标量(self) -> None:
        self.write_sections(
            behaviors=[{"name": "B1"}, {"name": "B2"}],
            rules=[{"name": "R1", "position": "后置", "behavior": "B1"},
                   {"name": "R2", "position": "后置", "behavior": "B2"}],
        )
        rules = self.load().rules
        self.assertEqual([r.behavior for r in rules], ["B1", "B2"])

    def test_M5_无新字段历史快照可加载(self) -> None:
        self.write_sections(
            concepts=[{"name": "C1", "attributes": [{"name": "a", "type": "string"}]}],
            behaviors=[{"name": "B1", "related_concepts": ["C1"]}],
            rules=[{"name": "R1", "related_behaviors": ["B1"]}],
        )
        data = self.load()
        self.assertEqual(data.concepts[0].terms, [])
        self.assertEqual(data.object_relations, [])
        self.assertEqual(data.functions, [])
        self.assertEqual(data.behaviors[0].from_status, "")
        self.assertEqual(data.behaviors[0].to_status, "")


class TestTargetSchemaNotPersisted(ContractCase):
    """契约 §2 数据引擎 target 形态（2026-12-04 方案 B：结构不落盘）

    目标输入/输出结构的唯一权威是工具自身的 inputSchema/outputSchema（设计期实时探询）；
    旧文件里的 params/response 残留键按 Pydantic extra='ignore' 读时丢弃，保存后物理消失。
    """

    def write_legacy_target(self) -> None:
        self.write_ontology([{"name": "B1"}])
        self.write_overlay("data_engines.yaml", "data_engines", [{
            "name": "e1",
            "behavior_name": "B1",
            "target": {
                "server_url": "http://x/mcp",
                "tool_name": "query_b",
                "params": {"materialCode": {"type": "string"}},
                "response": {"result": {"type": "array"}},
            },
        }], wrap=True)

    def test_旧结构快照读时丢弃(self) -> None:
        self.write_legacy_target()
        target = self.load().data_engines[0].target
        self.assertFalse(hasattr(target, "params"))
        self.assertFalse(hasattr(target, "response"))
        self.assertEqual(target.tool_name, "query_b")   # 端点字段照常保留

    def test_保存后结构快照物理消失(self) -> None:
        self.write_legacy_target()
        services.save_ontology_data(SC, ON, self.load())
        written = yaml.safe_load((self.onto_dir / "data_engines.yaml").read_text(encoding="utf-8"))
        engines = written["data_engines"] if isinstance(written, dict) else written
        self.assertNotIn("params", engines[0]["target"])
        self.assertNotIn("response", engines[0]["target"])
        self.assertEqual(engines[0]["target"]["tool_name"], "query_b")


class TestOpType(ContractCase):
    """契约 §3 操作类型推导（_resolve_op_type）——2026-09-07 起引擎不参与推导，空即 query"""

    def engines(self, *ds: dict) -> list[DataEngineItem]:
        return [DataEngineItem(**d) for d in ds]

    def test_T1_显式command优先(self) -> None:
        b = BehaviorItem(name="B1", op_type="command")
        self.assertEqual(self.resolve(b, self.engines(mcp_engine("B1", "query_tool"))), "command")

    def test_T2_显式query优先(self) -> None:
        b = BehaviorItem(name="B1", op_type="query")
        self.assertEqual(self.resolve(b, self.engines(mcp_engine("B1", "query_tool"))), "query")

    def test_T3_空op_type有引擎判query(self) -> None:
        b = BehaviorItem(name="B1")
        self.assertEqual(self.resolve(b, self.engines(mcp_engine("B1", "query_tool"))), "query")

    def test_T4_空op_type无引擎判query(self) -> None:
        b = BehaviorItem(name="B1")
        self.assertEqual(self.resolve(b, []), "query")


class TestEngineTitle(ContractCase):
    """数据引擎 title = 所属行为的中文名（2026-10-31：写盘前快照同步，单一权威源 = 行为 title）"""

    def test_引擎标题以行为中文名为准(self) -> None:
        self.write_ontology([{"name": "B1", "title": "创建订单"}])
        data = self.load()
        data.data_engines = [DataEngineItem(name="e1", title="手工乱填", behavior_name="B1")]
        services.save_ontology_data(SC, ON, data)
        self.assertEqual(self.load().data_engines[0].title, "创建订单")

    def test_行为改中文名后引擎标题跟随(self) -> None:
        self.write_ontology([{"name": "B1", "title": "创建订单"}])
        data = self.load()
        data.data_engines = [DataEngineItem(name="e1", behavior_name="B1")]
        services.save_ontology_data(SC, ON, data)
        # 模拟行为更新接口：改中文名后再次保存（save 出口统一同步）
        data = self.load()
        data.behaviors[0].title = "新建订单"
        services.save_ontology_data(SC, ON, data)
        self.assertEqual(self.load().data_engines[0].title, "新建订单")

    def test_行为无中文名时引擎标题为空串(self) -> None:
        # 与安全管控同口径：英文 name 不得写进"中文名"字段
        self.write_ontology([{"name": "B1"}])
        data = self.load()
        data.data_engines = [DataEngineItem(name="e1", title="残留旧名", behavior_name="B1")]
        services.save_ontology_data(SC, ON, data)
        self.assertEqual(self.load().data_engines[0].title, "")


class TestSecurityRosterTitle(ContractCase):
    """安全管控花名册的 title 快照：只取行为中文名，不回落英文 name。"""

    def test_行为有中文名时快照刷新(self) -> None:
        self.write_ontology([{"name": "B1", "title": "创建订单"}])
        roster = services._sync_securities_roster(self.load())
        self.assertEqual(roster[0].title, "创建订单")

    def test_行为无中文名时快照为空串而不是英文名(self) -> None:
        # 英文 name 写进"中文名"字段 = 语义污染，宁可留空由前端显示 '-'
        self.write_ontology([{"name": "B1"}])
        roster = services._sync_securities_roster(self.load())
        self.assertEqual(roster[0].title, "")


class TestDeployMergeLegacyKeys(unittest.TestCase):
    """部署合并的旧键兼容（2026-12-12 改名）：存量需求分片仍写 relations / concept。"""

    def test_旧键分片合并进新字段(self) -> None:
        from routers.deploy import _merge_yaml_files

        with tempfile.TemporaryDirectory() as tmp:
            shard = Path(tmp) / "旧分片.yaml"
            shard.write_text(yaml.safe_dump({
                "metadata": {"source_file": "需求.md"},
                "relations": [{"name": "HasX", "source": "C1", "target": "C2"}],
                "behaviors": [{"name": "B1", "concept": "C1"}],
            }, allow_unicode=True), encoding="utf-8")

            merged = _merge_yaml_files([shard], "v1")

        self.assertEqual([r.name for r in merged.object_relations], ["HasX"])
        self.assertEqual(merged.behaviors[0].related_concept, "C1")


if __name__ == "__main__":
    unittest.main()
