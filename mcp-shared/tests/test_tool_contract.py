"""schema 编译 + 发布契约测试（mcp-shared/tool_contract.py 的工具契约部分）。

运行：cd mcp-shared && python -m pytest tests -q

口径（2026-10-19 工具发布契约统一）：
- 分类标记单一来源 = JSON Schema 扩展键 x-category / x-title（不放 scope 内）；
- 本体上下文 x-ontology-scope 是**工具元数据**（schema 顶层，不进 properties），不是参数；
- ontology_id 在自建发布的工具面是**必填参数**（LLM 填写），执行底座据 scope 校验一致性；
- 系统参数（只有 ontology_id 路由键）执行前统一剥离，三类发布端共用 strip_system_params。
"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tool_contract import (  # noqa: E402
    CATEGORY_BEHAVIOR, CATEGORY_COMMON, CATEGORY_QUERY, CATEGORY_KEY, TITLE_KEY,
    SCOPE_KEY, SYSTEM_PARAMS, build_query_schema, is_engine_ready, owner_label,
    behavior_concept_names,
    params_to_input_schema, ready_behavior_names, require_ontology_id, require_ontology_match,
    require_scope_match, strip_ontology_scope, strip_system_params, with_category,
    with_ontology_scope,
)


# ─── require_ontology_id：调用契约必填 ─────────────────────────────────────────

def test_缺失ontology_id报错():
    with pytest.raises(ValueError, match="行为 QueryA 缺少 ontology_id"):
        require_ontology_id(None, "行为 QueryA")


def test_空串ontology_id报错():
    with pytest.raises(ValueError, match="函数 checkX 缺少 ontology_id"):
        require_ontology_id("", "函数 checkX")


def test_传入ontology_id原样返回():
    assert require_ontology_id(1, "行为 QueryA") == "1"   # 入口即归一为数字字符串
    assert require_ontology_id("2", "行为 QueryA") == "2"  # 类型规整不在本函数职责内


# ─── 系统参数剥离（三类发布端共用）─────────────────────────────────────────────

def test_剥离系统参数只留业务参数():
    args = {"ontology_id": 1, "rawMaterialId": "RM-1", "qty": 2}
    assert strip_system_params(args) == {"rawMaterialId": "RM-1", "qty": 2}


def test_剥离容忍空入参():
    assert strip_system_params(None) == {}
    assert strip_system_params({}) == {}


def test_系统参数集合定义():
    # SCOPE_KEY 是元数据键（x-ontology-scope），系统参数只有路由键
    assert SYSTEM_PARAMS == {"ontology_id"}
    assert SCOPE_KEY not in SYSTEM_PARAMS


def test_剥离本体元数据():
    schema = {"type": "object", "properties": {"qty": {"type": "integer"}},
              SCOPE_KEY: {"ontology_id": 1}, "required": ["qty"]}
    assert strip_ontology_scope(schema) == {"type": "object", "properties": {"qty": {"type": "integer"}},
                                            "required": ["qty"]}


# ─── 分类标记（单一来源）───────────────────────────────────────────────────────

def test_分类标记只注入类别():
    marked = with_category({"type": "object", "properties": {}}, CATEGORY_COMMON)
    assert marked[CATEGORY_KEY] == CATEGORY_COMMON
    assert marked["properties"] == {}  # 参数面不被污染


def test_分类标记不写中文名():
    """2026-10-30 反转：中文名权威值是工具级 title，``x-title`` 由容器启动时投影，编译侧不产出。

    单一写入点 = ``mcp_app.titled_tool_kwargs()``；编译期再写一份就是两个写入点。
    """
    for category in (CATEGORY_COMMON, CATEGORY_QUERY):
        marked = with_category({"type": "object"}, category)
        assert TITLE_KEY not in marked


# ─── 参数节点三键：title=中文名 / description=补充说明 / example=示例值 ──────────────

def test_参数三键各承一义且与源数据同形():
    schema, _ = params_to_input_schema(
        {"filterName": {"type": "string", "title": "原材料名称",
                        "description": "模糊匹配", "example": "高强度钢板", "required": True}},
        [], require_ontology_id=False)
    node = schema["properties"]["filterName"]
    assert node["title"] == "原材料名称"
    assert node["description"] == "模糊匹配"
    assert node["example"] == "高强度钢板"
    assert "required" not in node  # required 由父级数组聚合，不写进节点
    assert schema["required"] == ["filterName"]


def test_参数中文名不从description兜底():
    # 无 title → 就不产出 title；description 保持补充说明语义，不被提升为中文名
    schema, _ = params_to_input_schema(
        {"purchaseOrderId": {"type": "string", "description": "采购单号"}},
        [], require_ontology_id=False)
    node = schema["properties"]["purchaseOrderId"]
    assert "title" not in node
    assert node["description"] == "采购单号"


def test_参数无中文名时只留类型():
    schema, _ = params_to_input_schema(
        {"qty": {"type": "integer"}}, [], require_ontology_id=False)
    assert schema["properties"]["qty"] == {"type": "integer"}


# ─── 查询工具 schema ──────────────────────────────────────────────────────────

def test_查询工具schema_ontology_id必填():
    schema = build_query_schema({"keyword": {"type": "string"}})
    assert schema["required"] == ["ontology_id"]
    assert list(schema["properties"]) == ["ontology_id", "keyword"]
    # 注入参数自带中文名（源数据里没有这个参数，无从搬运）
    assert schema["properties"]["ontology_id"]["title"] == "本体ID"


def test_全局花名册无ontology_id():
    schema = build_query_schema({"keyword": {"type": "string"}}, requires_ontology=False)
    assert schema["required"] == []
    assert "ontology_id" not in schema["properties"]


# ─── 本体执行类：本体上下文元数据 + 分类标记 ───────────────────────────────────

def test_本体上下文写入顶层元数据且不污染参数面():
    scope = {"ontology_id": 1, "scenario_id": 1,
             "scenario_name": "生产调度", "ontology_name": "原材料采购和库存"}
    schema = with_ontology_scope(
        {"type": "object", "properties": {"currentStock": {"type": "number"}},
         "required": ["ontology_id"]},
        scope, CATEGORY_BEHAVIOR)
    assert schema[CATEGORY_KEY] == CATEGORY_BEHAVIOR
    assert TITLE_KEY not in schema                       # 中文名不在此编译（见上）
    assert schema[SCOPE_KEY] == scope
    assert "scope" not in schema["properties"]          # 不是参数
    assert SCOPE_KEY not in schema["properties"]        # 元数据也不混进 properties
    assert schema["properties"] == {"currentStock": {"type": "number"}}


def test_本体上下文缺省键自动省略():
    schema = with_ontology_scope({"type": "object", "properties": {}}, {"ontology_id": 7, "scenario_name": None},
                                 CATEGORY_BEHAVIOR)
    assert schema[SCOPE_KEY] == {"ontology_id": 7}


# ─── 参数 schema 编译：ontology_id 必填（自建发布唯一形态）──────────────────────

def test_必填形态_ontology_id进required且带填写说明():
    schema, conflicts = params_to_input_schema(
        {"qty": {"type": "integer", "required": True}}, require_ontology_id=True)
    assert schema["properties"]["ontology_id"]["type"] == "string"
    assert "const" not in schema["properties"]["ontology_id"]
    assert "ontology_id" in schema["required"]
    assert schema["required"] == ["ontology_id", "qty"]  # 本体 id 置首，业务必填其后
    assert "必填" in schema["properties"]["ontology_id"]["description"]
    assert conflicts == []


def test_注入参数ontology_id自带中文名():
    # 与用户定义参数不同：它不在源数据 params 里，中文名由编译器声明（不是从 description 兜底）
    schema, _ = params_to_input_schema({"qty": {"type": "integer"}}, require_ontology_id=True)
    assert schema["properties"]["ontology_id"]["title"] == "本体ID"
    # 只给系统参数补；业务参数没写 title 就仍然没有
    assert "title" not in schema["properties"]["qty"]


def test_无本体归属形态不出现ontology_id():
    schema, _ = params_to_input_schema({"qty": {"type": "integer"}}, require_ontology_id=False)
    assert "ontology_id" not in schema["properties"]
    assert schema["required"] == []


def test_require_ontology_id必须显式指定():
    with pytest.raises(TypeError):
        params_to_input_schema({})  # type: ignore[call-arg]


# ─── 归属一致性（契约 ④）：发布声明闸 ─────────────────────────────────────────

def test_scope一致时原样返回():
    scope = {"ontology_id": 1, "ontology_name": "原材料采购和库存"}
    assert require_scope_match(scope, 1, "函数 checkX") == 1
    # 数值表示差异（"1" / 1.0）按整数比较 —— 不能因表示不同而误拒合法调用
    assert require_scope_match(scope, "1", "函数 checkX") == "1"
    assert require_scope_match({"ontology_id": "1"}, 1, "函数 checkX") == 1


def test_scope不一致报错且文案含双方id与中文名():
    scope = {"ontology_id": 2, "ontology_name": "订单排程", "scenario_name": "生产调度"}
    with pytest.raises(ValueError) as ei:
        require_scope_match(scope, 1, "行为 CreatePurchaseRecord")
    msg = str(ei.value)
    assert "本体不一致" in msg
    assert "本体「订单排程」" in msg          # 报错的可读性：给 LLM 中文名，便于自纠
    assert "ontology_id=2" in msg and "ontology_id=1" in msg
    assert "场景「生产调度」" in msg
    assert "请传入 ontology_id=2" in msg     # 给出可执行的修复方向


def test_scope缺失时放行由数据归属闸兜底():
    # 设计期 REST 调用（不经自建发布）不带 scope → 这里不校验
    assert require_scope_match(None, 7, "函数 checkX") == 7
    assert require_scope_match({}, 7, "函数 checkX") == 7
    assert require_scope_match({"ontology_id": ""}, 7, "函数 checkX") == 7


# ─── 归属一致性（契约 ④）：数据归属闸 ─────────────────────────────────────────

def test_归属一致时原样返回():
    assert require_ontology_match(1, 1, "函数 checkX") == 1
    assert require_ontology_match(1, "1", "函数 checkX") == "1"
    assert require_ontology_match("1", 1, "函数 checkX") == 1
    assert require_ontology_match(1, 1.0, "函数 checkX") == 1.0


def test_归属不一致报错且文案含双方id与中文名():
    where = owner_label({"ontology_id": 2, "ontology_name": "订单排程", "scenario_name": "生产调度"})
    with pytest.raises(ValueError) as ei:
        require_ontology_match(2, 1, "行为 CreatePurchaseRecord", where)
    msg = str(ei.value)
    assert "归属校验失败" in msg
    assert "本体「订单排程」" in msg
    assert "ontology_id=2" in msg and "ontology_id=1" in msg


def test_归属声明缺失时放行():
    # 索引未命中（老数据 / 设计期 REST 入口缓存未命中）→ 不误伤
    assert require_ontology_match(None, 7, "函数 checkX") == 7
    assert require_ontology_match("", 7, "函数 checkX") == 7


def test_owner_label_格式化():
    assert owner_label(None) == ""
    assert owner_label({}) == ""                                     # 无本体名 → 空串（报错回落 id）
    assert owner_label({"ontology_id": 3, "ontology_name": "货品BOM及工艺"}) \
        == "本体「货品BOM及工艺」(ontology_id=3)"
    assert owner_label({"ontology_id": 1, "ontology_name": "原材料采购和库存", "scenario_name": "生产调度"}) \
        == "本体「原材料采购和库存」(ontology_id=1，场景「生产调度」)"


# ─── 就绪发布（契约 ⑥）：只有已映射（真能执行）的行为才发布为工具 ────────────────────

def _engine(behavior: str, *, url: str = "http://downstream/mcp", tool: str = "t", **over) -> dict:
    return {"name": f"E_{behavior}", "behavior_name": behavior,
            "target": {"server_url": url, "tool_name": tool}, **over}


def test_引擎可用判据_缺省即MCP且target齐备():
    assert is_engine_ready(_engine("B1")) is True
    assert is_engine_ready(_engine("B1", engine_type="MCP")) is True   # 显式标 MCP 同样就绪


def test_引擎不可用的各种情形():
    assert is_engine_ready(None) is False
    assert is_engine_ready("不是字典") is False
    assert is_engine_ready(_engine("B1", engine_type="SQL")) is False   # 已删除类型（executor 会报错）
    assert is_engine_ready(_engine("B1", tool="")) is False             # 半成品映射：缺 tool_name
    assert is_engine_ready(_engine("B1", url="   ")) is False           # 空白 url 等同未配


def test_就绪行为名_只含有可用引擎的行为():
    data = {"behaviors": [{"name": "B1"}, {"name": "B2"}, {"name": "B3"}],
            "data_engines": [_engine("B1"), _engine("B3", tool="")]}
    assert ready_behavior_names(data) == {"B1"}      # B2 未映射、B3 引擎不可用 → 均未就绪
    assert ready_behavior_names({}) == set()
    assert ready_behavior_names({"data_engines": [None, "x", {}]}) == set()   # 脏数据不炸


# ─── 行为关联概念：三态兼容（2026-12-12 改名 related_concept） ─────────────────

def test_行为关联概念_新键优先():
    assert behavior_concept_names({"related_concept": "C1", "concept": "C0"}) == ["C1"]
    assert behavior_concept_names({"related_concept": "C1", "related_concepts": ["Old"]}) == ["C1"]


def test_行为关联概念_旧标量兼容():
    assert behavior_concept_names({"concept": "C0"}) == ["C0"]


def test_行为关联概念_更旧数组兼容():
    assert behavior_concept_names({"related_concepts": ["A", "B"]}) == ["A", "B"]
    assert behavior_concept_names({"related_concepts": "A"}) == []          # 非数组按脏数据忽略


def test_行为关联概念_全空():
    assert behavior_concept_names({}) == []
    assert behavior_concept_names({"related_concept": ""}) == []


def test_duplicate_binding_is_not_publishable_even_if_one_target_is_ready():
    first, second = _engine("B"), _engine("B", tool="")
    for engines in ([first, second], [second, first], [first, first]):
        assert ready_behavior_names({"data_engines": engines}) == set()
    assert not is_engine_ready({"target": "invalid"})


def test_publish_scope_supports_legacy_and_current_settings():
    names = ["default", "legacy", "open", "off", "limited"]
    data = {"data_engines": [_engine(n) for n in names],
            "securities": [{"action_name": n, "scope": v} for n, v in zip(
                names[1:], ["everyone", ["everyone"], ["disable"], ["team"]])]}
    assert ready_behavior_names(data) == {"default", "legacy", "open"}
