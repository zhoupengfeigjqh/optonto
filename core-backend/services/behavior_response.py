"""行为返回结构（``response``）契约校验（业务层）。

口径唯一来源：``prompts/ontology_generate.py`` 的 behaviors 段（本体生成提示词）与
``.data/templates/onto_template.yaml`` 的 behaviors 样例——配置层 ``response`` 只描述
运行期统一信封里的 ``data`` 内容：

1. 不得出现 ``success`` / ``data`` / ``error`` / ``code`` 等包装层键；
2. 顶层键只能二选一：``result``（query 行为与创建类 command 行为）或 ``affected_rows``
   （状态变更 / 删除类 command 行为），不得混用；
3. ``result`` 必须是 ``type: array`` + ``items``（``type: object``，单条业务对象）；
4. ``affected_rows`` 必须是 ``type: integer``（影响行数）；
5. query 行为不得返回 ``affected_rows``——查询不产生影响行数。

值域归一在 Pydantic 层（静默），跨字段强耦合在此抛 ``InvalidInputError``（→ 400）。

单独成模块而非塞进 ``services/validators.py``：后者已贴近章程 II 的 500 行上限，
本条契约又自带一组常量与前缀判据，混在一起会继续膨胀。
"""

from errors import InvalidInputError
from schemas import BehaviorItem

# 运行期统一信封的包装层键：信封由执行器产出，配置层出现即为口径错误
WRAPPER_KEYS = ("success", "data", "error", "code", "message", "status_code")

# 返回结构的合法顶层键（二选一）
RESPONSE_KEYS = ("result", "affected_rows")

# 名称语义前缀：创建类 ↔ result；状态变更 / 删除类 ↔ affected_rows。
# 只做**交叉校验**——Receive / Deploy / Start 等无明确语义前缀的行为不参与推断，
# 避免把「收货入库」这类改名成本极高的行为误判成创建类。
RESULT_PREFIXES = ("Create", "Add", "Import", "Insert", "New")
AFFECTED_ROWS_PREFIXES = ("Update", "Delete", "Remove", "Cancel")


def _require_object(behavior: BehaviorItem, key: str, spec) -> dict:
    if not isinstance(spec, dict):
        raise InvalidInputError(
            f"行为 {behavior.name} 的 {key} 必须用对象描述（含 type 等字段），不能是字符串或列表"
        )
    return spec


def validate_result_shape(behavior: BehaviorItem, spec) -> None:
    """``result`` 结构：必须是单条业务对象的数组（禁止根数组平铺、禁止回显行对象）。"""
    spec = _require_object(behavior, "result", spec)
    type_name = str(spec.get("type") or "")
    if type_name != "array":
        raise InvalidInputError(
            f"行为 {behavior.name} 的 result 必须是数组（type: array），当前为「{type_name or '空'}」"
        )
    items = spec.get("items")
    if not isinstance(items, dict):
        raise InvalidInputError(
            f"行为 {behavior.name} 的 result 缺少 items"
            "（需用 type: object + properties 描述单条业务对象）"
        )
    if str(items.get("type") or "") != "object":
        raise InvalidInputError(
            f"行为 {behavior.name} 的 result.items 必须是对象（type: object），"
            f"当前为「{items.get('type') or '空'}」"
        )


def validate_affected_rows_shape(behavior: BehaviorItem, spec) -> None:
    """``affected_rows`` 结构：整数影响行数，禁止回显被操作对象。"""
    spec = _require_object(behavior, "affected_rows", spec)
    type_name = str(spec.get("type") or "")
    if type_name != "integer":
        raise InvalidInputError(
            f"行为 {behavior.name} 的 affected_rows 必须是整数（type: integer）表示影响行数，"
            f"当前为「{type_name or '空'}」"
        )


def validate_behavior_response(behavior: BehaviorItem) -> None:
    """行为返回结构校验（保存期，``routers/behaviors.py`` 的 POST / PUT 调用）。

    ``response`` 为空 → 放行：存量本体（``订单排程`` / ``货品BOM及工艺``）整批行为
    未声明返回结构，硬拦会让这些本体无法再保存编辑（治理不追溯存量）。
    """
    response = behavior.response or {}
    if not response:
        return

    keys = [str(k) for k in response]
    wrappers = [k for k in keys if k in WRAPPER_KEYS]
    if wrappers:
        raise InvalidInputError(
            f"行为 {behavior.name} 的返回结构不得包含包装层字段：{'、'.join(wrappers)}"
            "（只描述业务数据，success/data/error 信封由运行期统一产出）"
        )

    unknown = [k for k in keys if k not in RESPONSE_KEYS]
    if unknown:
        raise InvalidInputError(
            f"行为 {behavior.name} 的返回结构只允许 result 或 affected_rows，"
            f"当前含：{'、'.join(unknown)}"
        )
    if len(keys) > 1:
        raise InvalidInputError(
            f"行为 {behavior.name} 的返回结构只能二选一（result 或 affected_rows），不得混用"
        )

    if behavior.op_type == "query" and "affected_rows" in response:
        raise InvalidInputError(
            f"查询行为 {behavior.name} 不能返回 affected_rows（查询不产生影响行数），"
            "请改用 result 数组"
        )

    name = (behavior.name or "").strip()
    if "result" in response:
        validate_result_shape(behavior, response["result"])
        if name.startswith(AFFECTED_ROWS_PREFIXES):
            raise InvalidInputError(
                f"行为 {behavior.name} 按名称属状态变更 / 删除类，应返回 affected_rows"
                "（影响行数），不得回显被操作对象的整行数据"
            )
        return

    validate_affected_rows_shape(behavior, response["affected_rows"])
    if name.startswith(RESULT_PREFIXES):
        raise InvalidInputError(
            f"行为 {behavior.name} 按名称属创建类，应返回 result（新建记录的数组），"
            "不能用 affected_rows"
        )
