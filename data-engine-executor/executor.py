"""映射执行器：行为/引擎调用的唯一权威（迁自 core-backend services/data_engine.py）。
engine_type 收敛史：HTTP 型阶段五删除、SQL 型 2026-09-07 随 DB 映射整体删除——
现唯一形态 MCP：按 target.server_url/tool_name 做 MCP 分发（本服务对下游是 MCP Client，
映射代理形态：输入映射 → callTool → 输出映射；下游 isError 穿透为 RuntimeError）。
engine_type 字段已彻底删出 schema，缺省即 MCP；显式标其他类型的旧配置报错兜底。

传输无关：配置错误抛 ValueError（对应 HTTP 400），执行失败抛 RuntimeError（对应 500）；
HTTP 状态映射在 server.py 的 REST 层，MCP 协议层统一转 RuntimeError 置 isError。
"""

import asyncio
import json
import logging
from functools import lru_cache

from jsonschema import Draft202012Validator

import data_store
from tool_contract import (
    behavior_concept_names, engines_by_behavior, is_engine_ready, params_to_input_schema,
    related_concepts, restricted_behaviors, strip_system_params,
)
from envelope import AUTO, as_envelope, ok, tool_payload
from mapper import _complete_mapping, _translate_input, _translate_output
from timeouts import MCP_CALL_TIMEOUT_S

logger = logging.getLogger(__name__)

# ─── MCP 下游调用（engine_type: MCP 分发）────────────────────────────
# 逐调用建连（同一 task 内 connect→call→close），不做跨请求会话缓存：
# anyio cancel scope 不能跨 task 关闭，缓存会话在并发请求下关闭即炸（实测）。
# 调用频率低、内网握手代价小，正确性优先；总超时与平台 MCP 调用同口径 60s
# （mcp-shared/timeouts.py 唯一来源，2026-11-25 由 15s 上调）。
MCP_CALL_TIMEOUT = MCP_CALL_TIMEOUT_S


async def _mcp_call_tool(server_url: str, tool_name: str, arguments: dict,
                         headers: dict | None = None) -> dict:
    """callTool 下游 MCP：isError/超时/不可达 → RuntimeError（错误穿透，文档 §十）。

    headers：target.headers 配置的 HTTP 头（远程 MCP 鉴权，文档 §九.3），连接时携带。
    返回解析后的负载原文——文本通道优先（business-mcp 约定文本与 structuredContent 同负载）；
    无文本时退 structuredContent（第三方只回 structured 的情形）。
    它是不是统一信封由调用方按 ``target.envelope`` 判定，这里不做猜测。
    """
    from mcp import ClientSession
    from mcp.client.streamable_http import streamablehttp_client

    async def _once() -> dict:
        # 下游为 Streamable HTTP（/mcp 单端点）；无状态模式下每次调用建连即关，无会话残留。
        # 传输层 timeout 与调用上限取同一常量：曾写死 10s，会在 60s 调用上限生效前先截断长调用。
        async with streamablehttp_client(server_url, headers=headers or None,
                                         timeout=MCP_CALL_TIMEOUT_S) as (read, write, _):
            async with ClientSession(read, write) as session:
                await session.initialize()
                result = await asyncio.wait_for(
                    session.call_tool(tool_name, arguments), timeout=MCP_CALL_TIMEOUT)
        return tool_payload(result, error_prefix=f"下游 MCP 工具 {tool_name} 报错")

    try:
        return await asyncio.wait_for(_once(), timeout=MCP_CALL_TIMEOUT + 5)
    except RuntimeError:
        raise
    except Exception as e:
        raise RuntimeError(f"下游 MCP 不可达或超时（{server_url}）: {e}")


def _has_content(value) -> bool:
    """翻译后是否仍有实际内容：空字典/空列表（含逐层空）视为无内容，标量（含 None）视为有内容。"""
    if isinstance(value, dict):
        return any(_has_content(v) for v in value.values())
    if isinstance(value, list):
        return any(_has_content(v) for v in value)
    return True


def _check_mapping_duplicates(engine: dict) -> list[str]:
    """同一映射值被多个源字段指向（warn-only）。

    翻译是逐键写入 dict，两个源字段指向同一目标字段时后者覆盖前者——输入向丢参数、
    输出向丢字段，且无任何报错。设计期难自查，运行期记录成警告。
    """
    dupes = []
    for label in ("input_mapping", "output_mapping"):
        seen: dict = {}
        for src, dst in (engine.get(label) or {}).items():
            if not dst:
                continue  # 空串映射（本体属性在目标无来源）不产生目标路径
            if dst in seen:
                dupes.append(f"{label}: {seen[dst]} 与 {src} 同指 {dst}")
            else:
                seen[dst] = src
    return dupes


async def _call_engine_mcp(engine: dict, params: dict, *,
                           completed_input_mapping: dict | None = None) -> dict:
    """MCP 型引擎：输入映射 → callTool(target.server_url, target.tool_name) → 输出映射。

    ``completed_input_mapping`` 由 ``_execute`` 传入已补齐祖先的映射，避免同一次调用
    重复执行 ``_complete_mapping``；直接调用（如脚本/单测）不传时在此补齐，行为不变。
    """
    target = engine.get("target") or {}
    if not is_engine_ready(engine):
        raise ValueError("MCP 型数据引擎的 target 未配置 server_url / tool_name")
    server_url = target["server_url"].strip()
    tool_name = target["tool_name"].strip()
    for dupe in _check_mapping_duplicates(engine):
        logger.warning("映射值重复（翻译时后者覆盖前者）: %s", dupe)
    in_mapping = (completed_input_mapping if completed_input_mapping is not None
                  else _complete_mapping(engine.get("input_mapping") or {}))
    translated = _translate_input(params, in_mapping, mapping_completed=True)
    payload = await _mcp_call_tool(server_url, tool_name, translated,
                                   headers=target.get("headers") or None)
    # 解目标信封（口径由 target.envelope 决定）：映射只在 data 内做，信封字段永不参与
    envelope = as_envelope(payload, target.get("envelope") or AUTO)
    if not envelope["success"]:
        # 业务拒绝：原样透传（重试对"业务系统明确说不"没有意义），不映射、不补壳
        return envelope
    output_mapping = engine.get("output_mapping") or {}
    raw = envelope["data"]
    translated_out = _translate_output(raw, output_mapping)
    if output_mapping and _has_content(raw) and not _has_content(translated_out):
        # 白名单把映射字段全滤掉：映射目标路径与真实 data 结构不一致
        # （目标路径需与 data 内键对齐，如映射到 result[*].x 时 data 必须是 {"result": [...]}）
        logger.warning(
            "输出映射未命中任何字段（下游 data %s 被白名单滤空）：请核对输出映射的目标路径与工具的 data 结构",
            type(raw).__name__,
        )
    return ok(translated_out)


def _find_engine(data: dict, *, engine_name: str | None = None, behavior_name: str | None = None) -> dict | None:
    if behavior_name is not None:
        matches = engines_by_behavior(data).get(behavior_name, [])
        if len(matches) > 1:
            raise ValueError(f"行为「{behavior_name}」绑定了多个数据引擎，请先解决映射冲突")
    else:
        matches = [e for e in data.get("data_engines") or []
                   if isinstance(e, dict) and e.get("name") == engine_name]
        if len(matches) > 1:
            raise ValueError(f"数据引擎名称重复：{engine_name}")
    return matches[0] if matches else None


def _ensure_mcp(engine: dict, data: dict) -> None:
    """唯一引擎类型=MCP（SQL/HTTP 已删除）。缺省视为 MCP；显式标其他类型 → 报错防静默走错路。"""
    name = engine.get("behavior_name")
    if name in restricted_behaviors(data):
        raise ValueError(f"行为「{name}」的权限范围不允许当前调用")
    et = engine.get("engine_type")
    if et and et != "MCP":
        raise ValueError(f"引擎 {engine.get('name') or engine.get('behavior_name')} 是已删除的 {et} 型，"
                         f"请在映射页重新选择 MCP 服务与工具")


def _contract_fields(value, schema: dict, mapping: dict, path: str = ""):
    """按本体侧路径取行为契约与有效映射的交集，保留数组结构及标量原值。"""
    if isinstance(value, dict):
        fields = schema.get("properties", {})
        result = {}
        for key, item in value.items():
            child = f"{path}.{key}" if path else key
            if key in fields and child in mapping:
                result[key] = _contract_fields(item, fields[key], mapping, child)
        return result
    if isinstance(value, list):
        return [_contract_fields(item, schema.get("items", {}), mapping, path + "[*]") for item in value]
    return value


def _is_blank(value) -> bool:
    """空值判据：None、空串、空对象、空数组视为「未填写」。"""
    if value is None:
        return True
    if isinstance(value, str):
        return value == ""
    if isinstance(value, (dict, list)):
        return len(value) == 0
    return False


def _prune_blank_optional(value, schema: dict):
    """非必填字段的空值视为未提供：不参与契约校验，也不下发下游。

    连接测试对 string 参数默认发空串；可选字段留空时不应拿 enum/pattern 去打回，
    下游也应以「参数未传」处理（如 SQL 过滤条件不生效）。
    """
    if isinstance(value, dict):
        required = set(schema.get("required") or [])
        props = schema.get("properties") or {}
        result = {}
        for key, item in value.items():
            child = _prune_blank_optional(item, props.get(key) or {})
            if key not in required and (_is_blank(item) or _is_blank(child)):
                continue
            result[key] = child
        return result
    if isinstance(value, list):
        return [_prune_blank_optional(item, schema.get("items") or {}) for item in value]
    return value


@lru_cache(maxsize=128)
def _validator_for(schema_json: str) -> Draft202012Validator:
    """按 schema 内容缓存已编译的校验器：构造 Draft202012Validator 会全量 check_schema。

    键用 JSON 文本而非 dict（不可哈希）：schema 每次调用由 params_to_input_schema 重建，
    但内容确定——同一本体/行为的 schema 稳定命中，本体数据变更后内容变、自动换键。
    json_safe 由 params_to_input_schema 的输出形状保证（纯 JSON 兼容值）。
    """
    return Draft202012Validator(json.loads(schema_json))


def _check_contract(value, schema: dict, label: str) -> None:
    error = next(_validator_for(json.dumps(schema, sort_keys=True, default=str)).iter_errors(value), None)
    if error:
        location = error.json_path
        if error.validator == "required":
            missing = [k for k in error.validator_value if k not in error.instance]
            raise ValueError(f"行为{label} {location} 缺少必填字段或有效映射：{', '.join(missing)}")
        raise ValueError(f"行为{label} {location} 不符合契约：{error.validator}")


async def _execute(ontology_id: str, params: dict, *, engine_name=None, behavior_name=None,
                   location: tuple[str, str] | None = None) -> dict:
    """设计器和正式调用均以绑定行为为准，不允许按引擎名绕过契约。

    ``location`` 为调用入口已校验的行为归属 (scenario_name, ontology_name)：给出时直接读该本体，
    避免每次调用再全库扫描一遍 id → 名称；读盘放线程池，避免阻塞事件循环。
    """
    try:
        if location is not None:
            data = await asyncio.to_thread(data_store.load_ontology_data, location[0], location[1])
        else:
            data, _sc, _on = await asyncio.to_thread(data_store.load_ontology_data_by_id, ontology_id)
    except KeyError as e:
        raise ValueError(str(e))
    if engine_name is not None:
        selected = _find_engine(data, engine_name=engine_name)
        if selected is None:
            raise ValueError(f"数据引擎不存在: {engine_name}")
        behavior_name = selected.get("behavior_name")
    if not behavior_name:
        raise ValueError("缺少绑定行为")
    beh = next((b for b in data.get("behaviors") or [] if isinstance(b, dict) and b.get("name") == behavior_name), None)
    if beh is None:
        raise ValueError(f"行为不存在: {behavior_name}")
    engine = _find_engine(data, behavior_name=behavior_name)
    if engine is None:
        raise ValueError("该行为未绑定数据引擎，请先配置数据引擎")
    _ensure_mcp(engine, data)
    concepts = related_concepts(data, behavior_concept_names(beh))
    inputs, _ = params_to_input_schema(beh.get("params"), concepts, require_ontology_id=False)
    if not isinstance(params, dict):
        raise ValueError("行为参数必须是对象")
    completed_input_mapping = _complete_mapping(engine.get("input_mapping"))
    args = _contract_fields(strip_system_params(params), inputs, completed_input_mapping)
    args = _prune_blank_optional(args, inputs)
    _check_contract(args, inputs, "输入")
    # 返回侧只按 output_mapping 白名单换名并丢弃未映射字段；不按行为 response 契约校验/裁剪，
    # 避免映射拿到的数据因 required/类型/嵌套结构被拦掉（校验发生在下游已执行之后）
    return await _call_engine_mcp(engine, args, completed_input_mapping=completed_input_mapping)


async def execute_engine(ontology_id: str, engine_name: str, params: dict) -> dict:
    return await _execute(ontology_id, params, engine_name=engine_name)


async def execute_behavior(ontology_id: str, behavior_name: str, params: dict,
                           *, location: tuple[str, str] | None = None) -> dict:
    return await _execute(ontology_id, params, behavior_name=behavior_name, location=location)
