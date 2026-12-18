"""事务接口（``sql.mode = script``）的声明构建：步骤校验 → 输出结构 → 工具声明。

与自定义 SQL 的分工：
- ``custom`` 是「一条只读语句」，输出列靠探测或手工声明；
- ``script`` 是「多条语句、一个事务」，输出列**手工声明**（写步骤缺省 ``affected_rows``），
  创建期不连库、不探测（探测会真的执行写语句）。

校验口径（契约 `specs/016-transactional-interface/contracts/rest-api.md` §5）：
全部在创建期完成，message 必须能定位到第几步；执行期的参数绑定由 ``business-mcp`` 再兜一层。
"""

from errors import InvalidInputError
from services import sql_guard
from services.interface_schema import (
    columns_output_schema,
    normalize_output_columns,
    normalize_params,
    params_input_schema,
    require_tool_name,
)

MAX_STEPS = 20
STEP_OPS = ("insert", "update", "delete", "query")
WRITE_STEPS = ("insert", "update", "delete")

# 写步骤的输出只有影响行数可产出：声明成别的列既无法填充，也会让 outputSchema 说谎
AFFECTED_ROWS_COLUMN = {"name": "affected_rows", "type": "integer"}

_DEFAULT_TOOL_NAME = "tx_custom"
_DEFAULT_TITLE = "自定义事务"


def _tables_of(item: dict) -> list[str]:
    raw = item.get("tables")
    if raw is None:
        raise InvalidInputError("请至少勾选一张表")
    if not isinstance(raw, list):
        raise InvalidInputError("表清单必须是数组")
    tables = [str(name).strip() for name in raw if str(name).strip()]
    if not tables:
        raise InvalidInputError("请至少勾选一张表")
    return list(dict.fromkeys(tables))


def _expect_of(step: dict, field: str, index: int, label: str) -> int:
    value = step.get(field)
    if value is None:
        raise InvalidInputError(f"第 {index} 步：{label}")
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise InvalidInputError(f"第 {index} 步：期望行数必须是非负整数")
    return value


def _normalized_steps(item: dict, tables: list[str], declared: list[str]) -> list[dict]:
    """逐步校验并归一：语句类型、期望行数、参数归属都在这里一次判定。"""
    raw = item.get("steps")
    if not isinstance(raw, list) or not raw:
        raise InvalidInputError("自定义事务至少需要一个步骤")
    if len(raw) > MAX_STEPS:
        raise InvalidInputError(f"自定义事务最多 {MAX_STEPS} 个步骤")

    steps: list[dict] = []
    for index, step in enumerate(raw, 1):
        if not isinstance(step, dict):
            raise InvalidInputError(f"第 {index} 步：步骤必须是对象")
        op = str(step.get("op") or "").strip().lower()
        if op not in STEP_OPS:
            raise InvalidInputError(
                f"第 {index} 步：不支持的操作：{op or '（空）'}（可选 {'/'.join(STEP_OPS)}）")
        statement = str(step.get("statement") or "").strip()
        if not statement:
            raise InvalidInputError(f"第 {index} 步：请填写 SQL 语句")

        try:
            checked = sql_guard.validate_script_step(statement, op, tables)
        except InvalidInputError as exc:
            raise InvalidInputError(f"第 {index} 步：{exc.detail}") from exc
        undeclared = [name for name in checked["params"] if name not in declared]
        if undeclared:
            raise InvalidInputError(f"第 {index} 步：参数 {'、'.join(undeclared)} 未在接口参数中声明")

        entry: dict = {"op": op, "statement": checked["statement"]}
        if op in WRITE_STEPS:
            entry["expect_affected"] = _expect_of(step, "expect_affected", index, "写步骤必须声明期望影响行数")
        else:
            entry["expect_rows"] = _expect_of(
                step, "expect_rows", index, "守卫查询必须声明期望返回行数（0 表示必须不存在）")
        steps.append(entry)
    return steps


def _output_of(item: dict, steps: list[dict]) -> tuple[int, list[dict]]:
    """输出步骤与输出列：查询步必须手工声明；写步缺省为 ``affected_rows``。"""
    total = len(steps)
    raw_step = item.get("output_step")
    if raw_step in (None, ""):
        output_step = total
    elif isinstance(raw_step, bool) or not isinstance(raw_step, int):
        raise InvalidInputError(f"输出步骤必须是 1..{total} 的整数")
    else:
        output_step = raw_step
    if not 1 <= output_step <= total:
        raise InvalidInputError(f"输出步骤超出范围：{output_step}（共 {total} 步）")

    target = steps[output_step - 1]
    columns = normalize_output_columns(item.get("output_columns"))
    if target["op"] == "query":
        if not columns:
            raise InvalidInputError("输出步骤是查询步骤，请声明输出列")
        return output_step, columns

    if not columns:
        return output_step, [dict(AFFECTED_ROWS_COLUMN)]
    if [column["name"] for column in columns] != [AFFECTED_ROWS_COLUMN["name"]]:
        raise InvalidInputError(f"第 {output_step} 步：写步骤只能输出 affected_rows")
    return output_step, columns


def validate_script_op(item: dict) -> dict:
    """校验并归一一个事务操作声明；返回 ``{tables, params, steps, output_step, output_columns}``。"""
    if item.get("fuzzy"):
        raise InvalidInputError("事务接口不支持模糊查询")
    tables = _tables_of(item)
    params = normalize_params(item.get("sql_params"))
    declared = [param["name"] for param in params]

    warnings: list[str] = []
    steps = _normalized_steps(item, tables, declared)
    if not any(step["op"] in WRITE_STEPS for step in steps):
        raise InvalidInputError("事务至少需要一个写步骤（insert/update/delete）")

    output_step, output_columns = _output_of(item, steps)
    return {
        "tables": tables,
        "params": params,
        "steps": steps,
        "output_step": output_step,
        "output_columns": output_columns,
        "warnings": warnings,
    }


def script_output_schema(columns: list[dict]) -> dict:
    """配置层 ``outputSchema``（只描述 ``data``）：``steps`` 摘要 + 输出步骤结果。"""
    result = columns_output_schema(columns)
    return {
        "type": "object",
        "properties": {
            "steps": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "index": {"type": "integer"},
                        "op": {"type": "string"},
                        "affected_rows": {"type": "integer"},
                        "rows": {"type": "integer"},
                        "elapsed_ms": {"type": "integer"},
                    },
                    "required": ["index", "op", "elapsed_ms"],
                },
            },
            **result["properties"],
        },
        "required": ["steps", "result"],
    }


def script_description(connection_name: str, tables: list[str], steps: list[dict]) -> str:
    """工具描述：步数 + 连接 + 涉及表 + 破坏性提示（映射页与 LLM 都靠它判断风险）。"""
    return (
        f"按 {len(steps)} 步顺序执行事务（连接 {connection_name}；涉及 {'、'.join(tables)}）。"
        "破坏性操作：任一步失败整体回滚。"
    )


def build_script_tool(conn, item: dict) -> tuple[dict, list[str]]:
    """把一个事务操作编成工具声明；返回 ``(tool, warnings)``，非法输入抛 400。"""
    if not conn.allow_custom_sql:
        raise InvalidInputError("该连接未开启「允许自定义 SQL」，无法创建事务接口")

    plan = validate_script_op(item)
    warnings = list(plan["warnings"])
    write_steps = [step for step in plan["steps"] if step["op"] in WRITE_STEPS]
    warnings.insert(
        0,
        f"事务接口会执行写操作（共 {len(plan['steps'])} 步，其中 {len(write_steps)} 个写步骤），"
        "请使用具备必要权限的数据库账号",
    )
    if len(write_steps) < len(plan["steps"]):
        output = plan["output_step"]
        if plan["steps"][output - 1]["op"] == "query":
            warnings.append(f"第 {output} 步守卫查询同时作为结果输出，其余守卫查询只用于条件判断")
        else:
            warnings.append("守卫查询只用于条件判断，其结果不作为输出")

    sql = {
        "connection": conn.name,
        "op": "query",
        "mode": "script",
        "tables": plan["tables"],
        "params": plan["params"],
        "steps": plan["steps"],
        "output_step": plan["output_step"],
        "output_columns": plan["output_columns"],
    }
    tool = {
        "name": require_tool_name(item.get("tool_name"), _DEFAULT_TOOL_NAME),
        "title": str(item.get("title") or "").strip() or _DEFAULT_TITLE,
        "description": script_description(conn.name, plan["tables"], plan["steps"]),
        "sql": sql,
        "inputSchema": params_input_schema(plan["params"]),
        "outputSchema": script_output_schema(plan["output_columns"]),
    }
    return tool, warnings
