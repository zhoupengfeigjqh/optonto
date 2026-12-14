"""自定义 SQL 守卫：解析、语句类型判定、表白名单、参数提取与绑定（数据访问层之上，不连库）。

定位：**唯一**允许放行用户 SQL 的判定点（spec FR-023~FR-025、SC-010）。core 只解析不执行；
真正执行发生在 business-mcp，但两者共用同一套「单条 SELECT + 表白名单 + `:name` 参数」约定。

为什么用 sqlglot（plan D17）：正则会漏注释绕过与 CTE/UNION；sqlparse 只分词、拿不准表名。
判定口径：

- 只允许单条 ``SELECT`` / ``WITH ... SELECT``（UNION 仍属单条查询）；
- 拒绝 DML/DDL、多语句、``INTO OUTFILE``/``LOAD DATA``/``LOAD_FILE``/``SLEEP``/``BENCHMARK``；
- 拒绝 MySQL 可执行注释 ``/*! ... */``（sqlglot 会把它当注释丢弃，但 MySQL 会执行其中语句）；
- 所有 ``FROM``/``JOIN`` 表必须落在本次勾选的白名单内（CTE 名不算表）；
- 参数只允许 ``:name``，字符串常量里的 ``':x'`` 视为书写错误并报错（否则用户以为传了参却没绑上）。

失败一律 ``InvalidInputError``（400），message 必须指出具体原因（契约 §8.1）。
"""

import logging
import re

import sqlglot
from sqlglot import exp

from errors import InvalidInputError
from services.interface_schema import MAX_ROWS

logger = logging.getLogger("core-backend")

MAX_SQL_LEN = 20_000

# 参数名与工具名同一套标识符规则；不合法直接报错，避免把怪字符带进驱动绑定
PARAM_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")

# 直接出现在文本里的危险构造（sqlglot 对 INTO OUTFILE 会解析失败，这里先给可读原因）
_DANGEROUS_PHRASES = (
    ("into outfile", "禁止使用 SELECT ... INTO OUTFILE"),
    ("into dumpfile", "禁止使用 SELECT ... INTO DUMPFILE"),
    ("load data", "禁止使用 LOAD DATA"),
    ("load_file", "禁止使用 LOAD_FILE"),
    ("sleep(", "禁止使用 SLEEP"),
    ("benchmark(", "禁止使用 BENCHMARK"),
    ("get_lock(", "禁止使用 GET_LOCK"),
)
_EXECUTABLE_COMMENT = "/*!"
_FORBIDDEN_FUNCS = frozenset({"sleep", "benchmark", "load_file", "get_lock", "release_lock"})
_FORBIDDEN_NODES = (
    exp.Insert, exp.Update, exp.Delete, exp.Drop, exp.Create, exp.Alter,
    exp.Command, exp.Merge, exp.Into, exp.Set,
)
_ALLOWED_ROOTS = (exp.Select, exp.Union, exp.Subquery)
_PSEUDO_PARAM_RE = re.compile(r":([A-Za-z_][A-Za-z0-9_]*)")


def strip_comments(text: str) -> str:
    """剥离 ``--`` 行注释与 ``/* ... */`` 块注释（保留字符串常量原样）。"""
    out: list[str] = []
    i, n = 0, len(text)
    quote = ""
    while i < n:
        ch = text[i]
        if quote:
            out.append(ch)
            if ch == "\\" and i + 1 < n:
                out.append(text[i + 1])
                i += 2
                continue
            if ch == quote:
                quote = ""
            i += 1
            continue
        if ch in ("'", '"', "`"):
            quote = ch
            out.append(ch)
            i += 1
            continue
        if text.startswith("--", i):
            j = text.find("\n", i)
            i = n if j < 0 else j
            continue
        if text.startswith("/*", i):
            j = text.find("*/", i + 2)
            i = n if j < 0 else j + 2
            out.append(" ")
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def normalize(statement) -> str:
    """规范化语句文本：去首尾空白与**末尾**分号。

    单条查询末尾写 ``;`` 是常见书写习惯，但执行侧会把语句包成
    ``SELECT * FROM (<statement>) AS _q LIMIT n``——内层多一个分号就是 MySQL 1064
    （``near ') AS _probe LIMIT 0'``）。这里统一裁掉。

    只裁**末尾**：中间的分号仍由 ``_parse`` 判成多语句并拒绝（安全边界不变）。
    字符串常量以分号结尾（``... LIKE '%;'``）不受影响——文本末尾是引号，不是分号。
    """
    text = str(statement or "").strip()
    while text.endswith(";"):
        text = text[:-1].rstrip()
    return text


def _check_text(text: str) -> None:
    """文本级硬拦截（在解析前给出可读原因）。"""
    if _EXECUTABLE_COMMENT in text:
        raise InvalidInputError("禁止使用 MySQL 可执行注释（/*! ... */）")
    lowered = strip_comments(text).lower()
    for phrase, message in _DANGEROUS_PHRASES:
        if phrase in lowered:
            raise InvalidInputError(message)


def _mask_params(statement: str) -> tuple[str, dict[str, str]]:
    """把 ``:name`` 遮蔽成 ``:__pN`` 再解析。

    原因：``:from``/``:end`` 这类名字是 SQL 关键字，直接交给 sqlglot 会解析失败，
    而它们恰恰是最自然的业务参数名（规格与契约示例里也在用）。遮蔽后按位置映射回原名，
    既不改变用户书写，也不影响后续 ``bind`` 的绑定顺序。
    """
    out: list[str] = []
    originals: dict[str, str] = {}
    count = 0
    i, n = 0, len(statement)
    quote = ""
    while i < n:
        ch = statement[i]
        if quote:
            out.append(ch)
            if ch == "\\" and i + 1 < n:
                out.append(statement[i + 1])
                i += 2
                continue
            if ch == quote:
                quote = ""
            i += 1
            continue
        if ch in ("'", '"', "`"):
            quote = ch
            out.append(ch)
            i += 1
            continue
        if statement.startswith("--", i):
            j = statement.find("\n", i)
            j = n if j < 0 else j
            out.append(statement[i:j])
            i = j
            continue
        if statement.startswith("/*", i):
            j = statement.find("*/", i + 2)
            j = n if j < 0 else j + 2
            out.append(statement[i:j])
            i = j
            continue
        if ch == ":" and i + 1 < n and (statement[i + 1].isalpha() or statement[i + 1] == "_"):
            j = i + 1
            while j < n and (statement[j].isalnum() or statement[j] == "_"):
                j += 1
            key = f"__p{count}"
            count += 1
            originals[key] = statement[i + 1:j]
            out.append(f":{key}")
            i = j
            continue
        out.append(ch)
        i += 1
    return "".join(out), originals


def _parse(statement: str):
    try:
        parsed = sqlglot.parse(statement, read="mysql")
    except sqlglot.errors.ParseError as exc:
        raise InvalidInputError(f"SQL 解析失败：{str(exc).splitlines()[0][:200]}") from exc
    parsed = [item for item in parsed if item is not None]
    if not parsed:
        raise InvalidInputError("请填写 SQL 语句")
    if len(parsed) > 1:
        raise InvalidInputError("只允许单条 SQL")
    return parsed[0]


def _check_readonly(root) -> None:
    if not isinstance(root, _ALLOWED_ROOTS):
        raise InvalidInputError("只允许 SELECT / WITH 查询")
    for node in root.walk():
        if isinstance(node, _FORBIDDEN_NODES):
            raise InvalidInputError("只允许 SELECT / WITH 查询")
    for func in root.find_all(exp.Anonymous):
        if str(func.name or "").lower() in _FORBIDDEN_FUNCS:
            raise InvalidInputError(f"禁止使用 {str(func.name).upper()}")


def _cte_names(root) -> set[str]:
    return {cte.alias_or_name.lower() for cte in root.find_all(exp.CTE) if cte.alias_or_name}


def _check_tables(root, whitelist: list[str]) -> list[str]:
    allowed = {name.lower() for name in whitelist}
    ctes = _cte_names(root)
    used: list[str] = []
    for table in root.find_all(exp.Table):
        name = str(table.name or "").strip()
        if not name or name.lower() in ctes:
            continue
        if name.lower() not in allowed:
            raise InvalidInputError(f"表 {name} 不在本次选中的表内")
        if name not in used:
            used.append(name)
    return used


def _check_pseudo_params(root) -> None:
    """字符串常量里的 ``:x`` 是书写错误：用户以为绑了参，实际只是普通文本。"""
    for literal in root.find_all(exp.Literal):
        value = literal.this
        if not isinstance(value, str):
            continue
        match = _PSEUDO_PARAM_RE.search(value)
        if match:
            raise InvalidInputError(f"参数 {match.group(1)} 出现在字符串常量中，请改用 :{match.group(1)}")


def _placeholder_names(root) -> list[str]:
    """按出现顺序（含重复）提取遮蔽后的占位名。"""
    return [str(placeholder.name or "").strip() for placeholder in root.find_all(exp.Placeholder)]


def params_of(root, originals: dict[str, str]) -> list[str]:
    """按出现顺序去重还原出用户书写的参数名（``originals`` 是遮蔽前的原文映射）。"""
    names: list[str] = []
    for masked in _placeholder_names(root):
        if not masked:
            continue
        name = originals.get(masked, masked)
        if not PARAM_NAME_RE.match(name):
            raise InvalidInputError(f"参数名不合法：{name}（只允许字母、数字与下划线，且不以数字开头）")
        if name not in names:
            names.append(name)
    return names


def validate(statement, tables) -> dict:
    """校验自定义 SQL；通过返回 ``{ok, statement, tables, params, warnings}``，失败抛 400。

    ``statement`` 是**规范化后**（去末尾分号）的语句：落盘与包裹执行都应当用它，
    否则 ``SELECT * FROM (<statement>) ...`` 会因内层分号触发 MySQL 1064。
    """
    text = normalize(statement)
    if not text:
        raise InvalidInputError("请填写 SQL 语句")
    if len(text) > MAX_SQL_LEN:
        raise InvalidInputError(f"SQL 过长（上限 {MAX_SQL_LEN} 字符）")

    whitelist = [str(name).strip() for name in (tables or []) if str(name).strip()]
    if not whitelist:
        raise InvalidInputError("请先勾选本次使用的表")

    _check_text(text)
    masked, originals = _mask_params(text)
    root = _parse(masked)
    _check_readonly(root)
    used = _check_tables(root, whitelist)
    _check_pseudo_params(root)
    params = params_of(root, originals)

    warnings: list[str] = []
    if not root.find(exp.Limit):
        warnings.append(f"未指定 LIMIT，运行期将强制 {MAX_ROWS} 行上限")
    return {
        "ok": True,
        "statement": text,
        "tables": used or whitelist,
        "params": params,
        "warnings": warnings,
    }


_SCRIPT_WRITE_ROOTS = {"insert": exp.Insert, "update": exp.Update, "delete": exp.Delete}
_DDL_NODES = (exp.Drop, exp.Create, exp.Alter, exp.Command, exp.Merge, exp.Into, exp.Set)


def _root_label(root) -> str:
    if isinstance(root, (exp.Select, exp.Union, exp.Subquery)):
        return "SELECT"
    if isinstance(root, exp.Insert):
        return "INSERT"
    if isinstance(root, exp.Update):
        return "UPDATE"
    if isinstance(root, exp.Delete):
        return "DELETE"
    return type(root).__name__.upper()


def _check_write_statement(root, op: str) -> None:
    """写步骤：语句类型必须与声明的 ``op`` 一致，且不得夹带 DDL / 存储过程。"""
    expected = _SCRIPT_WRITE_ROOTS[op]
    if not isinstance(root, expected):
        raise InvalidInputError(f"语句是 {_root_label(root)}，与声明的 {op} 不一致")
    for node in root.walk():
        if isinstance(node, _DDL_NODES):
            raise InvalidInputError("禁止 DDL 与 REPLACE（只允许 INSERT/UPDATE/DELETE/SELECT）")
    for func in root.find_all(exp.Anonymous):
        if str(func.name or "").lower() in _FORBIDDEN_FUNCS:
            raise InvalidInputError(f"禁止使用 {str(func.name).upper()}")


def validate_script_step(statement, op: str, tables) -> dict:
    """校验事务接口的**单个步骤**；通过返回 ``{ok, statement, tables, params, warnings}``。

    与 ``validate``（只允许单条 SELECT）的区别：按 ``op`` 放行 INSERT/UPDATE/DELETE，
    但同样是「单条语句 + 表白名单 + ``:name`` 参数 + 无 DDL」；失败抛 400，
    message 不含步骤序号（由声明构建层补「第 N 步：」前缀）。
    """
    text = normalize(statement)
    if not text:
        raise InvalidInputError("请填写 SQL 语句")
    if len(text) > MAX_SQL_LEN:
        raise InvalidInputError(f"语句超过 {MAX_SQL_LEN} 字符")
    if op not in ("query", *_SCRIPT_WRITE_ROOTS):
        raise InvalidInputError(f"不支持的操作：{op or '（空）'}")

    whitelist = [str(name).strip() for name in (tables or []) if str(name).strip()]
    if not whitelist:
        raise InvalidInputError("请至少勾选一张表")

    _check_text(text)
    # REPLACE INTO 在 sqlglot 里会被解析成 Insert，必须按首关键字单独拦一道
    if text.lstrip().upper().startswith("REPLACE"):
        raise InvalidInputError("禁止 DDL 与 REPLACE（只允许 INSERT/UPDATE/DELETE/SELECT）")

    masked, originals = _mask_params(text)
    root = _parse(masked)
    if op == "query":
        _check_readonly(root)
    else:
        _check_write_statement(root, op)
    used = _check_tables(root, whitelist)
    _check_pseudo_params(root)

    warnings: list[str] = []
    if op == "query" and not root.find(exp.Limit):
        warnings.append(f"未指定 LIMIT，守卫查询建议限定行数（结果不计入输出）")
    return {
        "ok": True,
        "statement": text,
        "tables": used or whitelist,
        "params": params_of(root, originals),
        "warnings": warnings,
    }


def check_declared(params_in_sql: list[str], declarations: list[dict]) -> None:
    """SQL 里的每个参数都必须有声明；声明里也不许出现 SQL 中不存在的参数。"""
    declared = [str(item.get("name") or "").strip() for item in declarations or []]
    for name in declared:
        if not name:
            raise InvalidInputError("参数声明缺少名称")
        if not PARAM_NAME_RE.match(name):
            raise InvalidInputError(f"参数名不合法：{name}")
    missing = [name for name in params_in_sql if name not in declared]
    if missing:
        raise InvalidInputError(f"参数未声明类型：{'、'.join(missing)}")
    unknown = [name for name in declared if name not in params_in_sql]
    if unknown:
        raise InvalidInputError(f"参数 {'、'.join(unknown)} 未在 SQL 中使用")


def bind(statement: str, values: dict) -> tuple[str, tuple]:
    """把 ``:name`` 换成驱动占位符 ``%s``（同名重复按位置重复绑定）；缺值报 400。

    只替换**字符串常量与注释之外**的出现，避免把用户文本里的 ``:x`` 当成参数。
    注释必须跳过：``_mask_params``（校验阶段）就跳过注释，若这里不跳，``-- 备注 :x``
    这类语句会出现「校验通过、探测/运行期 400」的自相矛盾。
    """
    values = values or {}
    out: list[str] = []
    params: list = []
    i, n = 0, len(statement)
    quote = ""
    while i < n:
        ch = statement[i]
        if quote:
            out.append(ch)
            if ch == "\\" and i + 1 < n:
                out.append(statement[i + 1])
                i += 2
                continue
            if ch == quote:
                quote = ""
            i += 1
            continue
        if ch in ("'", '"', "`"):
            quote = ch
            out.append(ch)
            i += 1
            continue
        if statement.startswith("--", i):
            j = statement.find("\n", i)
            j = n if j < 0 else j
            out.append(statement[i:j])
            i = j
            continue
        if statement.startswith("/*", i):
            j = statement.find("*/", i + 2)
            j = n if j < 0 else j + 2
            out.append(statement[i:j])
            i = j
            continue
        if ch == ":" and i + 1 < n and (statement[i + 1].isalpha() or statement[i + 1] == "_"):
            j = i + 1
            while j < n and (statement[j].isalnum() or statement[j] == "_"):
                j += 1
            name = statement[i + 1:j]
            if name not in values:
                raise InvalidInputError(f"缺少参数值：{name}")
            out.append("%s")
            params.append(values[name])
            i = j
            continue
        out.append(ch)
        i += 1
    return "".join(out), tuple(params)
