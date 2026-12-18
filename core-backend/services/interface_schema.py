"""接口 schema 生成（纯函数，无 I/O）：列类型映射 + 四类操作的 inputSchema / outputSchema。

schema 在 core 生成（plan D3：唯一权威），business-mcp 只消费；因此本模块的产物直接进入
``.data/business_interfaces/interfaces.yaml``，字段口径见 ``specs/013-database-interfaces/data-model.md``。

两条不可越过的约定（章程 VI / spec FR-005）：
- ``outputSchema`` 只描述 ``data``：查询/回读统一放 ``data.result``，写操作放 ``data.affected_rows``，
  不得出现 ``success``/``data``/``error`` 信封字段；
- 标识符（表名/列名）只来自 ``information_schema`` 白名单，值一律走参数化——本模块只生成声明，
  不拼任何值。
"""

import re

from errors import InvalidInputError

# 单次查询行数口径（spec 013 FR-015/FR-028：上限 500、默认 100）。
# 默认必须**小于**上限，否则 offset 分页没有余量（默认值本身就是上限时，分页形同虚设）。
MAX_ROWS = 500
DEFAULT_LIMIT = 100

OP_TITLES = {"query": "查询", "create": "新增", "update": "修改", "delete": "删除"}
_WRITE_OPS = ("create", "update", "delete")

TOOL_NAME_RE = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]*$")


# ─── 接口涉及的表（唯一口径）─────────────────────────────────────────────────


def source_tables(sql: dict) -> list[str]:
    """接口引用的表清单——表型单表与自定义 SQL 多表的**唯一**读取口径。

    落盘形态按模式分两种（data-model §2）：表/视图型写 ``table``（单个，运行期定位行用），
    自定义 SQL 写 ``tables``（sqlglot 解析出的白名单）。投影、表存在性检查、缺失标注都必须
    从这里取——曾经各自只读 ``table``，导致自定义接口在列表里永远显示为空。

    返回去重保序后的清单：同名表只出现一次（人工编辑的 ``tables`` 可能重复）。
    """
    result: list[str] = []
    table = str(sql.get("table") or "").strip()
    if table:
        result.append(table)
    for entry in sql.get("tables") or []:
        name = str(entry or "").strip()
        if name and name not in result:
            result.append(name)
    return result


# ─── 类型映射（data-model §3 / §3.1）─────────────────────────────────────────

_STRING_TYPES = frozenset({"char", "varchar", "tinytext", "text", "mediumtext", "longtext"})
# 模糊查询只支持字符串列（enum 的取值本身是字符串，也按字符串处理；decimal/date 等不参与）
_FUZZY_TYPES = _STRING_TYPES | frozenset({"enum"})
_INT_TYPES = frozenset({"tinyint", "smallint", "mediumint", "int", "integer", "bigint"})
_DECIMAL_TYPES = frozenset({"decimal", "numeric"})
_FLOAT_TYPES = frozenset({"float", "double", "real"})
_DATE_TYPES = frozenset({"date"})
_DATETIME_TYPES = frozenset({"datetime", "timestamp"})

_TINYINT_BOOL_RE = re.compile(r"^tinyint\(1\)", re.IGNORECASE)
_LENGTH_RE = re.compile(r"\((\d+)")
_ENUM_RE = re.compile(r"^enum\((.*)\)$", re.IGNORECASE | re.DOTALL)
_QUOTED_RE = re.compile(r"'((?:[^']|'')*)'")

_DECIMAL_NOTE = "小数字符串，保精度"
_OTHER_NOTE = "二进制或暂不支持的类型，按字符串返回"

# 驱动类型码（mysql FIELD_TYPE）→ JSON Schema（data-model §3.1：探测拿不到 data_type，单独映射）
_CODE_SCHEMAS: dict[int, dict] = {
    1: {"type": "integer"},                              # TINY（不推断 boolean，避免误判）
    2: {"type": "integer"},                              # SHORT
    3: {"type": "integer"},                              # LONG
    4: {"type": "number"},                               # FLOAT
    5: {"type": "number"},                               # DOUBLE
    7: {"type": "string", "format": "date-time"},        # TIMESTAMP
    8: {"type": "integer"},                              # LONGLONG
    9: {"type": "integer"},                              # INT24
    10: {"type": "string", "format": "date"},            # DATE
    11: {"type": "string"},                              # TIME
    12: {"type": "string", "format": "date-time"},       # DATETIME
    13: {"type": "integer"},                             # YEAR
    16: {"type": "integer"},                             # BIT
    245: {"type": "object"},                             # JSON
    246: {"type": "string", "description": _DECIMAL_NOTE},   # NEWDECIMAL
    249: {"type": "string"}, 250: {"type": "string"},    # TINY_BLOB / MEDIUM_BLOB
    251: {"type": "string"}, 252: {"type": "string"},    # LONG_BLOB / BLOB
    0: {"type": "string", "description": _DECIMAL_NOTE},     # DECIMAL
}


def _column_length(column_type: str) -> int | None:
    """从 ``varchar(64)`` 这类列类型里取长度；取不到返回 None。"""
    match = _LENGTH_RE.search(str(column_type or ""))
    return int(match.group(1)) if match else None


def _enum_values(column_type: str) -> list[str]:
    """解析 ``enum('a','b')`` 的候选值（支持 ``''`` 转义与值内逗号）。"""
    match = _ENUM_RE.match(str(column_type or "").strip())
    if not match:
        return []
    return [raw.replace("''", "'") for raw in _QUOTED_RE.findall(match.group(1))]


def json_schema_of_column(column: dict) -> dict:
    """把 ``information_schema`` 的列信息映射为 JSON Schema 属性（含 ``description``）。"""
    data_type = str(column.get("data_type") or "").strip().lower()
    column_type = str(column.get("column_type") or "").strip()
    comment = str(column.get("comment") or "").strip()

    note = ""
    if data_type == "tinyint" and _TINYINT_BOOL_RE.match(column_type):
        schema: dict = {"type": "boolean"}
    elif data_type in _INT_TYPES:
        schema = {"type": "integer"}
        if data_type == "bigint":
            schema["format"] = "int64"
    elif data_type in _DECIMAL_TYPES:
        schema = {"type": "string"}
        note = _DECIMAL_NOTE
    elif data_type in _FLOAT_TYPES:
        schema = {"type": "number"}
    elif data_type in _DATE_TYPES:
        schema = {"type": "string", "format": "date"}
    elif data_type in _DATETIME_TYPES:
        schema = {"type": "string", "format": "date-time"}
    elif data_type == "enum":
        schema = {"type": "string"}
        values = _enum_values(column_type)
        if values:
            schema["enum"] = values
    elif data_type == "json":
        schema = {"type": "object"}
    elif data_type in _STRING_TYPES:
        schema = {"type": "string"}
        length = _column_length(column_type)
        if length is not None:
            schema["maxLength"] = length
    else:
        # blob / binary / 几何 / set / year 等：按字符串生成，不阻断生成（data-model §3 末行）
        schema = {"type": "string"}
        note = _OTHER_NOTE

    description = comment or note
    if description:
        schema["description"] = description
    return schema


def is_fuzzy_column(column: dict) -> bool:
    """该列是否支持模糊查询（仅字符串类列；数值/日期/小数等仍走精确匹配）。"""
    return str(column.get("data_type") or "").strip().lower() in _FUZZY_TYPES


def normalize_fuzzy(value) -> bool:
    """模糊查询开关：缺省 False，显式传值必须是布尔（避免「"false"」这类字符串被当成真）。"""
    if value is None:
        return False
    if not isinstance(value, bool):
        raise InvalidInputError("模糊查询开关必须是布尔值")
    return value


def json_schema_of_type_code(type_code) -> dict:
    """探测结果的驱动类型码 → JSON Schema（与 ``json_schema_of_column`` 分开，避免误用）。"""
    try:
        code = int(type_code)
    except (TypeError, ValueError):
        return {"type": "string"}
    return dict(_CODE_SCHEMAS.get(code, {"type": "string"}))


# ─── 命名与列选择 ─────────────────────────────────────────────────────────────


def default_tool_name(op: str, table: str) -> str:
    """默认工具名 ``op_<table>``；表名里的非法字符替换为下划线（标识符规则同 FR-004）。"""
    slug = re.sub(r"[^A-Za-z0-9_]", "_", str(table or "").strip())
    if slug and not (slug[0].isalpha() or slug[0] == "_"):
        slug = f"t_{slug}"
    return f"{op}_{slug or 'table'}"


def require_tool_name(value, fallback: str) -> str:
    name = str(value or "").strip() or fallback
    if not TOOL_NAME_RE.match(name):
        raise InvalidInputError(f"工具名不合法：{name}（只允许字母、数字与下划线，且不以数字开头）")
    return name


def _pk_columns(columns: list[dict]) -> list[str]:
    return [str(c.get("name")) for c in columns if str(c.get("column_key") or "").upper() == "PRI"]


def _pick(op_input: dict, key: str, default: list[str]) -> list[str]:
    """显式传了 ``key``（哪怕是空数组）就用它；没传才用默认。"""
    if key in op_input and op_input[key] is not None:
        return [str(name) for name in op_input[key]]
    return list(default)


def _ensure_columns(names: list[str], by_name: dict, table: str) -> list[str]:
    missing = [name for name in names if name not in by_name]
    if missing:
        raise InvalidInputError(f"列不存在：{'、'.join(missing)}（表 {table}）")
    return names


def _result_schema(select: list[str], by_name: dict) -> dict:
    return {
        "type": "object",
        "properties": {
            "result": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {name: json_schema_of_column(by_name[name]) for name in select},
                },
            }
        },
        "required": ["result"],
    }


def _affected_rows_schema() -> dict:
    return {
        "type": "object",
        "properties": {"affected_rows": {"type": "integer"}},
        "required": ["affected_rows"],
    }


def _input_schema(op: str, fields: list[str], by_name: dict, required: list[str],
                  require_any: list[str] | None = None,
                  fuzzy_fields: list[str] | None = None) -> dict:
    fuzzy = set(fuzzy_fields or [])
    properties: dict = {}
    for name in fields:
        prop = json_schema_of_column(by_name[name])
        if name in fuzzy:
            note = "模糊匹配（包含）"
            prop["description"] = f"{prop['description']}；{note}" if prop.get("description") else note
        properties[name] = prop
    if op == "query":
        properties["limit"] = {"type": "integer", "minimum": 1, "maximum": MAX_ROWS, "default": DEFAULT_LIMIT}
        properties["offset"] = {"type": "integer", "minimum": 0, "default": 0}
    schema: dict = {"type": "object", "properties": properties}
    if required:
        schema["required"] = list(required)
    if require_any and len(require_any) > 1:
        # 「至少传一个」= anyOf 里每个分句各要求一个字段（只支持一组）
        schema["anyOf"] = [{"required": [name]} for name in require_any]
    return schema


REQUIRE_MODES = ("none", "all", "any")


def _require_groups(spec, fields: list[str], table: str) -> tuple[list[str], list[str]]:
    """入参必填方式 → ``(required_all, require_any)``；``fields`` 为已选过滤字段。

    ``none``（缺省，全可选）/ ``all``（全必传，走 ``required``）/ ``any``（至少传一个，
    走 ``anyOf``）。只支持**一组** OR：``fields`` 是组的成员（缺省 = 全部已选过滤字段），
    组外字段保持可选。单字段的 ``any`` 等价于必填，直接落到 ``required``。
    """
    if not isinstance(spec, dict):
        return [], []
    mode = str(spec.get("mode") or "none").strip().lower()
    if mode not in REQUIRE_MODES:
        raise InvalidInputError(f"必填方式只能是 {'/'.join(REQUIRE_MODES)}，当前为「{mode or '空'}」")
    if mode == "none":
        return [], []

    picked = spec.get("fields")
    if picked is None:
        group = list(fields)
    else:
        if not isinstance(picked, list):
            raise InvalidInputError("必填方式的字段列表必须是数组")
        group = [str(name) for name in picked]
        missing = [name for name in group if name not in fields]
        if missing:
            raise InvalidInputError(
                f"必填方式的字段必须是已选过滤字段，当前含未选中的：{'、'.join(missing)}（表 {table}）"
            )
    if not group:
        raise InvalidInputError("设置必填方式前请先选择过滤字段")
    if mode == "all":
        return group, []
    if len(group) == 1:
        return group, []
    return [], group


_DESCRIPTIONS = {
    "query": "查询 {table}（连接 {conn}）；{filters}，默认返回 {limit} 行。",
    "create": "向 {table} 插入一行（连接 {conn}）。破坏性操作：会写入业务数据。",
    "update": "修改 {table} 的记录（连接 {conn}）。破坏性操作：会覆盖业务数据。",
    "delete": "删除 {table} 的记录（连接 {conn}）。破坏性操作：会删除业务数据。",
}


def _filter_note(require_all: list[str], require_any: list[str]) -> str:
    """query 描述里的过滤口径（中文写进工具描述：``anyOf`` 常被调用方忽略，必须说清）。"""
    if require_all:
        return f"过滤条件 {'、'.join(require_all)} 必传"
    if require_any:
        return f"过滤条件 {'、'.join(require_any)} 至少需传一个"
    return "过滤条件均可选"


def build_tools(connection_name: str, schema: dict, ops: list[dict]) -> tuple[list[dict], list[str]]:
    """按表结构生成工具声明；返回 ``(tools, warnings)``，非法输入抛 400。

    ``ops`` 为请求里的单表操作数组（``mode`` 缺省/``table``）；``custom`` 分支由
    ``services.database_interfaces`` 单独处理（需要探测，属异步路径）。
    """
    table = str(schema.get("table") or "").strip()
    columns = list(schema.get("columns") or [])
    if not table:
        raise InvalidInputError("表名不能为空")
    if not columns:
        raise InvalidInputError(f"表 {table} 结构读取为空，无法生成接口")

    by_name = {str(c["name"]): c for c in columns}
    pk = _pk_columns(columns)
    is_view = str(schema.get("type") or "").upper() == "VIEW"

    if not ops:
        raise InvalidInputError("请至少选择一个操作")

    tools: list[dict] = []
    warnings: list[str] = []
    seen: set[str] = set()

    for item in ops:
        op = str(item.get("op") or "").strip().lower()
        if op not in OP_TITLES:
            raise InvalidInputError(f"不支持的操作：{op or '（空）'}")
        if op in seen:
            raise InvalidInputError(f"重复的操作：{op}")
        seen.add(op)
        if is_view and op in _WRITE_OPS:
            raise InvalidInputError(f"视图 {table} 不支持 {OP_TITLES[op]}")
        if op in ("update", "delete") and not pk:
            raise InvalidInputError(f"表 {table} 无主键，无法安全定位行")

        select: list[str] = []
        write: list[str] = []
        where: list[str] = []
        required: list[str] = []
        require_all: list[str] = []
        require_any: list[str] = []
        fuzzy = normalize_fuzzy(item.get("fuzzy"))
        fuzzy_fields: list[str] = []
        if fuzzy and op != "query":
            raise InvalidInputError("只有查询接口支持模糊查询")

        if op == "query":
            select = _ensure_columns(_pick(item, "output_fields", [c["name"] for c in columns]), by_name, table)
            where = _ensure_columns(_pick(item, "params", []), by_name, table)
            if not select:
                raise InvalidInputError("查询接口至少需要选择一个返回列")
            # 必填方式（缺省全可选）：none / all（required）/ any（anyOf，只支持一组）
            require_all, require_any = _require_groups(item.get("require"), where, table)
            if fuzzy:
                fuzzy_fields = [name for name in where if is_fuzzy_column(by_name[name])]
        elif op == "create":
            write = _ensure_columns(
                _pick(item, "params", [c["name"] for c in columns if not c.get("auto_increment")]), by_name, table)
            if not write:
                raise InvalidInputError("新增接口至少需要一个写入列")
            auto = [name for name in write if by_name[name].get("auto_increment")]
            if auto:
                raise InvalidInputError(f"自增列不能作为写入列：{'、'.join(auto)}")
            select = _ensure_columns(_pick(item, "output_fields", [c["name"] for c in columns]), by_name, table)
            required = [
                name for name in write
                if not by_name[name].get("nullable") and by_name[name].get("column_default") is None
            ]
        elif op == "update":
            default_write = [c["name"] for c in columns if c["name"] not in pk and not c.get("auto_increment")]
            write = _ensure_columns(_pick(item, "params", default_write), by_name, table)
            if not write:
                raise InvalidInputError("修改接口至少需要一个可修改列")
            required = list(pk)
        else:  # delete
            required = list(pk)

        name = require_tool_name(item.get("tool_name"), default_tool_name(op, table))
        title = str(item.get("title") or "").strip() or f"{OP_TITLES[op]} {table}"
        sql = {
            "connection": connection_name,
            "op": op,
            "table": table,
            "select": select,
            "write": write,
            "where": where,
            "pk": list(pk),
        }
        if op == "query":
            if require_all:
                sql["require_all"] = list(require_all)
            if require_any:
                sql["require_any"] = list(require_any)
            if fuzzy:
                sql["fuzzy"] = True
                if fuzzy_fields:
                    sql["fuzzy_fields"] = list(fuzzy_fields)
                else:
                    warnings.append("过滤字段中没有字符串类型的列，模糊查询不会生效")
            input_schema = _input_schema(
                op, where, by_name, require_all, require_any, fuzzy_fields=fuzzy_fields)
            output_schema = _result_schema(select, by_name)
        elif op == "create":
            input_schema = _input_schema(op, write, by_name, required)
            output_schema = _result_schema(select, by_name) if select else _affected_rows_schema()
        elif op == "update":
            input_schema = _input_schema(op, [*pk, *write], by_name, required)
            output_schema = _affected_rows_schema()
        else:
            input_schema = _input_schema(op, pk, by_name, required)
            output_schema = _affected_rows_schema()

        description = _DESCRIPTIONS[op].format(
            table=table, conn=connection_name, limit=DEFAULT_LIMIT,
            filters=_filter_note(require_all, require_any),
        )
        if op == "query" and fuzzy_fields:
            description += f"模糊查询已开启：字符串过滤字段 {'、'.join(fuzzy_fields)} 按包含匹配（空串视为未传）。"
        tools.append({
            "name": name,
            "title": title,
            "description": description,
            "sql": sql,
            "inputSchema": input_schema,
            "outputSchema": output_schema,
        })

    if is_view:
        warnings.append(f"视图 {table} 仅支持查询")
    elif not pk:
        warnings.append(f"表 {table} 无主键，已禁用 修改/删除")
    return tools, warnings


# ─── 自定义 SQL 的 schema ────────────────────────────────────────────────────

PARAM_TYPES = ("string", "integer", "number", "boolean")


def normalize_params(items) -> list[dict]:
    """参数声明归一化：``name`` 与合法 ``type`` 必填（FR-026：未声明类型不得保存）。"""
    result: list[dict] = []
    seen: set[str] = set()
    for item in items or []:
        if not isinstance(item, dict):
            raise InvalidInputError("参数声明必须是对象")
        name = str(item.get("name") or "").strip()
        if not name:
            raise InvalidInputError("参数声明缺少名称")
        if name in seen:
            raise InvalidInputError(f"参数重复：{name}")
        seen.add(name)
        param_type = str(item.get("type") or "").strip()
        if param_type not in PARAM_TYPES:
            raise InvalidInputError(f"参数 {name} 缺少合法类型（{ '/'.join(PARAM_TYPES) }）")
        entry: dict = {"name": name, "type": param_type}
        if item.get("required"):
            entry["required"] = True
        for key in ("description", "format"):
            value = str(item.get(key) or "").strip()
            if value:
                entry[key] = value
        enum_values = item.get("enum")
        if isinstance(enum_values, list) and enum_values:
            entry["enum"] = [str(value) for value in enum_values]
        result.append(entry)
    return result


def normalize_output_columns(items) -> list[dict]:
    """手工声明输出列：名称 + 类型必填（FR-027 的兜底路径）。"""
    result: list[dict] = []
    for item in items or []:
        if not isinstance(item, dict):
            raise InvalidInputError("输出列声明必须是对象")
        name = str(item.get("name") or "").strip()
        column_type = str(item.get("type") or "").strip()
        if not name or column_type not in PARAM_TYPES:
            raise InvalidInputError("输出列必须同时给出名称与类型")
        entry = {"name": name, "type": column_type}
        description = str(item.get("description") or "").strip()
        if description:
            entry["description"] = description
        result.append(entry)
    return result


def custom_require_any(spec, params: list[dict]) -> list[str]:
    """自定义 SQL 的「至少传一个」组：成员必须是已声明参数，且至少两个。

    自定义模式下 AND 由逐参数 ``:required`` 表达（已写进 ``inputSchema.required``），
    所以这里只接受 ``mode: any``；传 ``all`` 会被明确拒绝，避免用户误以为能改语句里
    已写死的必填口径。
    """
    if not isinstance(spec, dict):
        return []
    mode = str(spec.get("mode") or "none").strip().lower()
    if mode == "none":
        return []
    if mode != "any":
        raise InvalidInputError(
            "自定义 SQL 的必填方式只支持「至少传一个」；全部必传请逐个参数标注 :required"
        )
    fields = spec.get("fields")
    if not isinstance(fields, list):
        raise InvalidInputError("「至少传一个」的参数列表必须是数组")
    names = [str(name).strip() for name in fields if str(name).strip()]
    known = [param["name"] for param in params]
    unknown = [name for name in names if name not in known]
    if unknown:
        raise InvalidInputError(f"「至少传一个」的参数必须是已声明参数，当前含：{'、'.join(unknown)}")
    if len(set(names)) < 2:
        raise InvalidInputError("「至少传一个」至少需要两个参数；单参数请标注 :required")
    return list(dict.fromkeys(names))


def params_input_schema(params: list[dict], require_any: list[str] | None = None,
                        fuzzy: bool = False) -> dict:
    properties: dict = {}
    required: list[str] = []
    for param in params:
        prop: dict = {"type": param["type"]}
        for key in ("description", "format", "enum"):
            if param.get(key):
                prop[key] = param[key]
        if fuzzy and param["type"] == "string":
            note = "模糊匹配（包含）"
            prop["description"] = f"{prop['description']}；{note}" if prop.get("description") else note
        properties[param["name"]] = prop
        if param.get("required"):
            required.append(param["name"])
    schema: dict = {"type": "object", "properties": properties}
    if required:
        schema["required"] = list(required)
    if require_any and len(require_any) > 1:
        schema["anyOf"] = [{"required": [name]} for name in require_any]
    return schema


def columns_output_schema(columns: list[dict]) -> dict:
    if not columns:
        raise InvalidInputError("输出列不得为空：请探测输出或手工声明")
    return {
        "type": "object",
        "properties": {
            "result": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        column["name"]: {k: v for k, v in column.items() if k != "name"}
                        for column in columns
                    },
                },
            }
        },
        "required": ["result"],
    }
