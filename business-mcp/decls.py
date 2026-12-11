"""声明加载与校验（无 mcp 依赖，server.py 与单测共用）。

唯一来源：``BUSINESS_CONFIG_DIR/business_interfaces/interfaces.yaml``——由 core 生成、用户在前端设计的
``sql`` 声明。存量 REST 声明（``config/tools.yaml`` / ``endpoint`` 分支）已于 T068 下线删除。

配置错误=运维事故：缺必填字段、``op`` 非法、工具名重复即抛 ``ValueError`` 启动失败，
不静默跳过——本服务由人手工运维，启动日志必须一眼看到错在哪（data-model §4.3）。

容错口径（与 core 对齐）：文件缺失/空文件 → 空清单（服务照常启动，spec FR-012）；
YAML 损坏 → 启动失败并打印文件路径。``outputSchema`` 是**配置层的 data 结构**，
协议层的 ``{success,data,error}`` 由 server 包装，此处不收信封。
"""

import re
from pathlib import Path

import yaml

TOOL_NAME_RE = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]*$")

SQL_OPS = ("query", "create", "update", "delete")
SQL_MODES = ("table", "custom")
PARAM_TYPES = ("string", "integer", "number", "boolean")
MAX_STATEMENT_LEN = 20_000


def _read_yaml(path) -> dict:
    """缺失/空文件 → ``{}``；损坏 → ``ValueError``（带路径与解析原因）。"""
    file_path = Path(path)
    if not file_path.exists():
        return {}
    try:
        raw = yaml.safe_load(file_path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ValueError(f"声明文件解析失败: {file_path}（{exc}）") from exc
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise ValueError(f"声明文件顶层必须是对象: {file_path}")
    return raw


def _require_text(value, where: str, field: str) -> str:
    text = str(value or "").strip()
    if not text:
        raise ValueError(f"{where}: 缺少必填字段 {field}")
    return text


def _string_list(value, where: str, field: str, *, required: bool) -> list[str]:
    if value is None:
        items: list = []
    elif isinstance(value, list):
        items = value
    else:
        raise ValueError(f"{where}: {field} 必须是数组")
    # 元素类型先判：标识符只能是字符串，先 ``str()`` 再判会让「数字/布尔混在列表里」静默通过
    if any(not isinstance(item, str) for item in items):
        raise ValueError(f"{where}: {field} 的元素必须是字符串")
    names = [item.strip() for item in items if item.strip()]
    if required and not names:
        raise ValueError(f"{where}: {field} 不能为空")
    return names


def _validate_require_groups(sql: dict, where: str) -> None:
    """``sql.require_all`` / ``sql.require_any``：必填组合声明必须落在过滤字段内、且不并存。

    语义（design-contract 2026-12-07）：``require_all`` = 全部必传（AND），
    ``require_any`` = 至少传一个（OR，只支持一组）。二者都是 ``where`` 的子集；
    同时声明会让「至少一个」与「全部」互相矛盾，故直接判声明非法。
    """
    filters = _string_list(sql.get("where"), where, "sql.where", required=False)
    require_all = _string_list(sql.get("require_all"), where, "sql.require_all", required=False)
    require_any = _string_list(sql.get("require_any"), where, "sql.require_any", required=False)
    if require_all and require_any:
        raise ValueError(f"{where}: sql.require_all 与 sql.require_any 不能同时声明")
    for field, names in (("require_all", require_all), ("require_any", require_any)):
        extra = [name for name in names if name not in filters]
        if extra:
            raise ValueError(f"{where}: sql.{field} 含未声明的过滤字段 {'、'.join(extra)}")
    if len(require_any) == 1:
        raise ValueError(f"{where}: sql.require_any 至少需要两个字段（单字段请用 require_all）")


def _validate_sql(sql: dict, where: str) -> None:
    """``sql`` 分支校验：按操作判必填组合（data-model §2.1）。"""
    _require_text(sql.get("connection"), where, "sql.connection")
    op = str(sql.get("op") or "").strip().lower()
    if op not in SQL_OPS:
        raise ValueError(f"{where}: sql.op 必须是 {'/'.join(SQL_OPS)}")
    mode = str(sql.get("mode") or "table").strip().lower()
    if mode not in SQL_MODES:
        raise ValueError(f"{where}: sql.mode 必须是 {'/'.join(SQL_MODES)}")

    if mode == "custom":
        _validate_custom_sql(sql, where, op)
        return

    _require_text(sql.get("table"), where, "sql.table")
    if op == "query":
        _string_list(sql.get("select"), where, "sql.select", required=True)
        _validate_require_groups(sql, where)
    elif op == "create":
        _string_list(sql.get("write"), where, "sql.write", required=True)
    elif op == "update":
        _string_list(sql.get("write"), where, "sql.write", required=True)
        _string_list(sql.get("pk"), where, "sql.pk", required=True)
    else:  # delete
        _string_list(sql.get("pk"), where, "sql.pk", required=True)


def _validate_custom_sql(sql: dict, where: str, op: str) -> None:
    if op != "query":
        raise ValueError(f"{where}: 自定义 SQL 只允许 op=query")
    _string_list(sql.get("tables"), where, "sql.tables", required=True)
    statement = _require_text(sql.get("statement"), where, "sql.statement")
    if len(statement) > MAX_STATEMENT_LEN:
        raise ValueError(f"{where}: sql.statement 超过 {MAX_STATEMENT_LEN} 字符")

    params = sql.get("params") or []
    if not isinstance(params, list):
        raise ValueError(f"{where}: sql.params 必须是数组")
    names: list[str] = []
    for index, param in enumerate(params):
        if not isinstance(param, dict):
            raise ValueError(f"{where}: sql.params[{index}] 必须是对象")
        names.append(_require_text(param.get("name"), f"{where}.params[{index}]", "name"))
        if str(param.get("type") or "").strip() not in PARAM_TYPES:
            raise ValueError(f"{where}: sql.params[{index}].type 必须是 {'/'.join(PARAM_TYPES)}")

    require_any = _string_list(sql.get("require_any"), where, "sql.require_any", required=False)
    if _string_list(sql.get("require_all"), where, "sql.require_all", required=False):
        raise ValueError(f"{where}: 自定义 SQL 不支持 sql.require_all（全部必传请用参数 required 标记）")
    unknown = [name for name in require_any if name not in names]
    if unknown:
        raise ValueError(f"{where}: sql.require_any 含未声明的参数 {'、'.join(unknown)}")
    if len(require_any) == 1:
        raise ValueError(f"{where}: sql.require_any 至少需要两个参数（单参数请用 required 标记）")


def _validate_schemas(decl: dict, where: str) -> None:
    for field in ("inputSchema", "outputSchema"):
        schema = decl.get(field)
        if not isinstance(schema, dict) or not schema:
            raise ValueError(f"{where}: 缺少必填字段 {field}（映射页自动提取的权威来源）")
        if schema.get("type") != "object":
            raise ValueError(f"{where}: {field} 的 type 必须是 object")


def load_interface_decls(path) -> dict[str, dict]:
    """加载 ``interfaces.yaml`` → ``{工具名: 声明}``；任何一条不合法即抛 ``ValueError``。"""
    raw = _read_yaml(path)
    tools = raw.get("tools")
    if tools is None:
        return {}
    if not isinstance(tools, list):
        raise ValueError(f"{Path(path)}: tools 必须是数组")

    decls: dict[str, dict] = {}
    for index, decl in enumerate(tools):
        where = f"tools[{index}]({decl.get('name', '?')})" if isinstance(decl, dict) else f"tools[{index}]"
        if not isinstance(decl, dict):
            raise ValueError(f"{where}: 条目必须是映射")

        name = str(decl.get("name") or "").strip()
        if not TOOL_NAME_RE.match(name):
            raise ValueError(f"{where}: 工具名不合法（只允许字母、数字与下划线，且不以数字开头）")
        if name in decls:
            raise ValueError(f"{where}: 工具名重复")

        _require_text(decl.get("title"), where, "title")
        _require_text(decl.get("description"), where, "description")
        _validate_schemas(decl, where)

        sql = decl.get("sql")
        if not isinstance(sql, dict):
            raise ValueError(f"{where}: 必须声明 sql（REST 分支已下线）")
        _validate_sql(sql, where)
        _validate_custom_output(sql, decl, where)

        decls[name] = decl
    return decls


def _validate_custom_output(sql: dict, decl: dict, where: str) -> None:
    """自定义 SQL 的输出列不得为空（探测结果或手工声明，data-model §4.3）。"""
    if str(sql.get("mode") or "table").lower() != "custom":
        return
    items = (((decl.get("outputSchema") or {}).get("properties") or {}).get("result") or {}).get("items") or {}
    if not (items.get("properties") or {}):
        raise ValueError(f"{where}: 自定义 SQL 的 outputSchema.result.items.properties 不能为空")
