"""自建发布的工具清单编译契约（真实 .data 驱动）。

核心断言（2026-10-19 工具发布契约统一后）：
- ``ontology_id`` 是**必填参数**（LLM 填写），不再 const、不再由容器注入；
- 本体上下文 ``x-ontology-scope`` 是**工具元数据**（schema 顶层，不进 properties），
  只含本体身份四元组，不含冗余 name（工具名即行为/函数裸名）；
- 分类标记取真实归位（本体函数 / 本体行为）；
- 行为未就绪（未完成数据引擎映射）拒发（契约 ⑥：清单里有、调用必失败就是违约）；
- 勾选项不存在报 404 语义（NotFoundError）；
- 容器配置不含 ontology_id（归属只存一处：工具元数据）。

运行：cd core-backend && python -m unittest tests.test_mcp_publish_compile -v
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from errors import InvalidInputError, NotFoundError  # noqa: E402
from repositories import metadata  # noqa: E402
from services import mcp_publish_registry as store  # noqa: E402
from services.mcp_contract_bridge import CATEGORY_BEHAVIOR, CATEGORY_FUNCTION  # noqa: E402


def _ontologies():
    """列出 .data 中真实存在的本体 (ontology_id, ontology_name, data_dict)。"""
    from services import load_ontology_data
    out = []
    for item in metadata.list_all_ontologies():
        oid = item.get("id")
        located = metadata.get_ontology_name_by_id(oid) if oid is not None else None
        if not located:
            continue
        out.append((oid, located[1], load_ontology_data(*located).model_dump()))
    return out


class FunctionCompileCase(unittest.TestCase):
    def setUp(self):
        self.picked = None
        for oid, on_name, data in _ontologies():
            for fn in data.get("functions") or []:
                if (fn or {}).get("name"):
                    self.picked = (oid, on_name, fn["name"])
                    return
        if not self.picked:
            self.skipTest(".data 中无可用本体函数")

    def test_ontology_id_required_for_caller(self):
        oid, _, fname = self.picked
        _, tools = store.compile_tools(oid, store.KIND_ONTOLOGY_FUNCTION, [fname])
        schema = tools[0]["inputSchema"]
        prop = schema["properties"]["ontology_id"]
        self.assertEqual(prop["type"], "string")          # id 是数字字符串，不是 integer
        self.assertNotIn("const", prop)                 # 不再是发布绑定值
        self.assertIn("ontology_id", schema["required"])  # LLM 必须填写
        self.assertIn("必填", prop["description"])
        self.assertEqual(prop["title"], "本体ID")        # 注入参数自带中文名（2026-10-30）

    def test_工具中文名存放在tool级title而非x_title(self):
        """2026-10-30 反转：快照只存协议字段同名键 ``title``，``x-title`` 由容器启动时投影。"""
        # 当前版本的函数由本体编辑决定，不绑定特定业务数据或本体 ID。
        oid, fn = next((oid, fn) for oid, _, data in _ontologies()
                       for fn in data["functions"] if fn.get("title"))
        _, tools = store.compile_tools(oid, store.KIND_ONTOLOGY_FUNCTION, [fn["name"]])
        tool = tools[0]
        self.assertEqual(tool["title"], fn["title"])
        self.assertNotIn("x-title", tool["inputSchema"])     # 编译侧不再写私有键

    def test_ontology_scope_metadata_and_category_present(self):
        """2026-10-30：归类与本体归属存**工具级字段**，不混进参数 schema（容器启动时投影成 x- 键）。"""
        oid, on_name, fname = self.picked
        _, tools = store.compile_tools(oid, store.KIND_ONTOLOGY_FUNCTION, [fname])
        tool = tools[0]
        schema = tool["inputSchema"]
        self.assertEqual(tool["category"], CATEGORY_FUNCTION)
        scope = tool["ontologyScope"]
        self.assertEqual(scope["ontology_id"], oid)
        self.assertEqual(scope["ontology_name"], on_name)
        # 快照里的参数 schema 只有参数：三个 x- 键一个都不留（由发布容器启动时投影）
        for key in ("x-category", "x-ontology-scope", "x-title", "x-publish-service"):
            self.assertNotIn(key, schema)
        # 元数据不是参数：不进 properties，也不含冗余 name（工具名即裸名）
        self.assertNotIn("scope", schema["properties"])
        self.assertNotIn("name", scope)

    def test_required_contains_ontology_id_only_as_system_param(self):
        oid, _, fname = self.picked
        _, tools = store.compile_tools(oid, store.KIND_ONTOLOGY_FUNCTION, [fname])
        schema = tools[0]["inputSchema"]
        self.assertNotIn("scope", schema["required"])
        self.assertEqual(schema["required"][0], "ontology_id")  # 系统参数置首，业务必填其后

    def test_unknown_item_raises_not_found(self):
        oid, _, _ = self.picked
        with self.assertRaises(NotFoundError):
            store.compile_tools(oid, store.KIND_ONTOLOGY_FUNCTION, ["__不存在的函数__"])


class BehaviorCompileCase(unittest.TestCase):
    def _ready_behavior(self):
        from services.mcp_contract_bridge import ready_behavior_names
        for oid, on_name, data in _ontologies():
            ready = ready_behavior_names(data)
            for b in data.get("behaviors") or []:
                if (b or {}).get("name") in ready:
                    return oid, on_name, b["name"]
        return None

    def test_ready_behavior_compiles_with_behavior_category(self):
        picked = self._ready_behavior()
        if not picked:
            self.skipTest(".data 中无就绪行为（未完成数据引擎映射）")
        oid, on_name, bname = picked
        ontology_name, tools = store.compile_tools(oid, store.KIND_BEHAVIOR, [bname])
        self.assertEqual(ontology_name, on_name)
        tool = tools[0]
        schema = tool["inputSchema"]
        self.assertEqual(tool["category"], CATEGORY_BEHAVIOR)
        self.assertEqual(tool["ontologyScope"]["ontology_id"], oid)
        self.assertIn("ontology_id", schema["required"])

    def test_unready_behavior_rejected(self):
        """契约 ⑥：未就绪行为不发布（否则清单承诺了必失败的调用）。"""
        from services.mcp_contract_bridge import ready_behavior_names
        target = None
        for oid, on_name, data in _ontologies():
            ready = ready_behavior_names(data)
            for b in data.get("behaviors") or []:
                name = (b or {}).get("name")
                if name and name not in ready:
                    target = (oid, name)
                    break
            if target:
                break
        if not target:
            self.skipTest(".data 中没有未就绪行为（全部已映射）")
        with self.assertRaises(InvalidInputError):
            store.compile_tools(target[0], store.KIND_BEHAVIOR, [target[1]])


class BuildEntryCase(unittest.TestCase):
    def test_build_entry_end_to_end_with_temp_registry(self):
        import tempfile
        picked = None
        for oid, on_name, data in _ontologies():
            for fn in data.get("functions") or []:
                if (fn or {}).get("name"):
                    picked = (oid, fn["name"])
                    break
            if picked:
                break
        if not picked:
            self.skipTest(".data 中无可用本体函数")
        with tempfile.TemporaryDirectory() as tmp:
            origin = store.REGISTRY_FILE
            store.REGISTRY_FILE = Path(tmp) / "publishes.json"
            try:
                entry = store.build_entry(ontology_id=picked[0], name="svc-e2e",
                                          kind=store.KIND_ONTOLOGY_FUNCTION, items=[picked[1]],
                                          host_port=8055, transport=store.TRANSPORT_SSE)
            finally:
                store.REGISTRY_FILE = origin
        self.assertEqual(entry["name"], "svc-e2e")
        self.assertEqual(entry["host_port"], 8055)
        self.assertEqual(entry["transport"], "sse")
        self.assertEqual(entry["items"], [picked[1]])
        self.assertTrue(entry["container_name"].startswith(store.CONTAINER_PREFIX))
        self.assertGreaterEqual(len(entry["token"]), 16)
        # 容器配置只带工具（本体归属在每个工具的 ontologyScope 里），不重复存 ontology_id
        config = store.build_publish_config(entry)
        self.assertNotIn("ontology_id", config)
        self.assertEqual(config["tools"][0]["ontologyScope"]["ontology_id"], entry["ontology_id"])
        self.assertEqual(config["tools"][0]["category"], CATEGORY_FUNCTION)

    def test_ontology_id_must_be_positive_int_string(self):
        with self.assertRaises(InvalidInputError):
            store.validate_ontology_id("abc")
        with self.assertRaises(InvalidInputError):
            store.validate_ontology_id(0)
        self.assertEqual(store.validate_ontology_id("3"), "3")   # 数字字符串，不转 int
        self.assertEqual(store.validate_ontology_id(3), "3")     # 入参为 int 时也归一为字符串


if __name__ == "__main__":
    unittest.main()
