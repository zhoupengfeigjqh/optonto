"""统一返回信封 —— 本体函数 / 公共函数 / 本体行为 / 目标 MCP 工具共用一份实现。

为什么单独成模块：信封是跨服务线上契约。此前函数归一处、执行器出口、业务 MCP 出口各写一份，
于是同一平台上出现三种形状（`{success,data,error}` / `{status_code,data}` / 裸业务体），
映射层只能靠"壳换壳"猜测。包装/解包/识别收在这里，语义才不会分叉。

信封：``{"success": bool, "data": any, "error": {"code": str, "message": str} | None}``

- 失败三分：异常/超时/不可达/HTTP≥400 → 上抛（MCP ``isError``，可重试）；
  业务拒绝 → ``success=False`` + ``error``（不重试）；结果不可用 → ``success=True``，由 data 内字段表达。
- ``data`` 恒为对象：数组放进业务字段（查询类为 ``data.result``），
  这样 ``structuredContent``、映射路径与前端拍平三处同一口径，不需要"根数组"形态。

目标侧口径（``target.envelope``）：
``auto``（默认，顶层 success 为布尔才认作信封）/ ``success_data_error``（确定包信封）/ ``none``（整包即 data）。
第三方 MCP 的返回形状不受平台约束，误判时显式设 ``none``。
"""

import json

SUCCESS = "success"
DATA = "data"
ERROR = "error"

AUTO = "auto"
ALWAYS = "success_data_error"
NEVER = "none"
MODES = (AUTO, ALWAYS, NEVER)


def ok(data) -> dict:
    """成功信封。"""
    return {SUCCESS: True, DATA: data, ERROR: None}


def fail(code, message) -> dict:
    """业务失败信封（不重试；系统故障请用抛异常表达）。"""
    return {SUCCESS: False, DATA: None, ERROR: {"code": str(code), "message": str(message)}}


def tool_payload(result, *, error_prefix: str = "工具报错"):
    """设计期试调和执行期共享的 MCP 解析规则：文本优先，空文本回退结构化数据。"""
    text = "".join(getattr(block, "text", "") or "" for block in (getattr(result, "content", None) or []))
    if getattr(result, "isError", False):
        raise RuntimeError(f"{error_prefix}: {text[:300] or '未知错误'}")
    if not text.strip():
        structured = getattr(result, "structuredContent", None)
        return structured if structured is not None else text
    try:
        return json.loads(text)
    except ValueError:
        return text


def is_envelope(payload) -> bool:
    """顶层 ``success`` 必须是布尔——业务负载自带 success 字段时，不能当成信封解。"""
    return (
        isinstance(payload, dict)
        and isinstance(payload.get(SUCCESS), bool)
        and DATA in payload
    )


def as_envelope(payload, mode: str = AUTO) -> dict:
    """把目标返回归一成信封。

    ``success_data_error`` 下形状不符即报错：那是配置错误，静默降级会让"数据丢失"变成
    "一个看起来成功的空结果"，比直接失败更难排查。
    """
    if mode not in MODES:
        raise ValueError(f"未知信封口径: {mode}（可选 {', '.join(MODES)}）")
    if mode == NEVER:
        return ok(payload)
    if not is_envelope(payload):
        if mode == ALWAYS:
            raise ValueError(
                "目标工具未返回约定信封 {success,data,error}；"
                f"按源头形状把它改成 target.envelope: {NEVER} 或 auto")
        return ok(payload)
    return {SUCCESS: payload[SUCCESS], DATA: payload.get(DATA), ERROR: payload.get(ERROR)}


def json_safe(payload):
    """把负载转成 JSON 安全值（``datetime`` / ``Decimal`` 等 → 字符串）。

    为什么必须做：MCP 的 ``structuredContent`` 会被 SDK 按工具的 ``outputSchema`` 校验，
    而 SQL 结果里的 ``datetime`` 是 Python 对象、schema 声明的是 ``string``，直传就会得到
    ``Output validation error: datetime.datetime(...) is not of type 'string'``。
    走一次 ``json.dumps(default=str)`` 再反解：类型被落地，且与 TextContent 通道同源
    ——不会出现"文本里是字符串、结构化里是对象"的双口径。
    """
    return json.loads(json.dumps(payload, ensure_ascii=False, default=str))


def data_schema_to_output_schema(data_schema: dict | None) -> dict:
    """配置层的 data 结构 → 协议层 outputSchema（对外声明的线上真实形状）。

    ``interfaces.yaml`` 只写 data，服务端在 list_tools 时用它包一层，避免"配置一份、线上另一份"。
    data 的类型补 ``null``：业务失败时 data 为 null（``{success:false,data:null,error:{...}}``），
    协议声明不放开这个值，客户端按 schema 校验会直接把失败信封判成"输出非法"。
    """
    data = dict(data_schema or {"type": "object"})
    kind = data.get("type", "object")
    kinds = [kind] if isinstance(kind, str) else list(kind)
    data["type"] = kinds if "null" in kinds else [*kinds, "null"]
    return {
        "type": "object",
        "properties": {
            SUCCESS: {"type": "boolean"},
            DATA: data,
            ERROR: {"type": ["object", "null"]},
        },
        "required": [SUCCESS, DATA, ERROR],
    }


def envelope_data_schema(output_schema: dict | None) -> dict | None:
    """协议层 outputSchema → 配置层 data 结构；未包装（第三方无信封）返回 ``None``。

    调用方约定：``None`` 时退回 ``output_schema`` 本身当映射基准。
    这里把包装时补的 ``null`` 类型摘回去——映射与展示只面对配置层那一份结构。
    """
    if not isinstance(output_schema, dict):
        return None
    props = output_schema.get("properties")
    if not (isinstance(props, dict) and isinstance(props.get(SUCCESS), dict) and DATA in props):
        return None
    data = dict(props[DATA]) if isinstance(props[DATA], dict) else {}
    kind = data.get("type")
    if isinstance(kind, list):
        rest = [k for k in kind if k != "null"]
        if len(rest) == 1:
            data["type"] = rest[0]
        elif rest:
            data["type"] = rest
    return data
