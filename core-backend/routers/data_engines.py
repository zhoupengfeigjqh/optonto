"""数据引擎（本体行为 → 目标 MCP 工具映射）CRUD 与智能映射 API。

分层（章程 II）：本模块为接口层，只做参数接收与响应组装；错误一律抛领域异常
（``errors``），状态码由 ``main.py`` 全局处理器统一映射。
"""

import json

from fastapi import APIRouter
from pydantic import BaseModel, Field

from errors import DomainError, InternalError, NotConfiguredError, NotFoundError

from dependencies import get_ontology_names
from schemas import DataEngineItem
from services import load_ontology_data
from services.engine_bindings import apply_analysis, remove_binding, save_binding
from llm_utils import llm_json

router = APIRouter(prefix="/api/ontologies/{ontology_id}/data-engines", tags=["数据引擎"])


# ─── CRUD ──────────────────────────────────────────────────────────────────────

@router.get("")
async def list_data_engines(ontology_id: str):
    sc_name, on_name = await get_ontology_names(ontology_id)
    data = load_ontology_data(sc_name, on_name)
    return data.data_engines


@router.post("", status_code=201)
async def create_data_engine(ontology_id: str, item: DataEngineItem):
    sc_name, on_name = await get_ontology_names(ontology_id)
    save_binding(sc_name, on_name, item)
    return item


@router.put("/{engine_name}")
async def update_data_engine(ontology_id: str, engine_name: str, item: DataEngineItem):
    sc_name, on_name = await get_ontology_names(ontology_id)
    save_binding(sc_name, on_name, item, original=engine_name)
    return item


@router.delete("/{engine_name}")
async def delete_data_engine(ontology_id: str, engine_name: str):
    sc_name, on_name = await get_ontology_names(ontology_id)
    remove_binding(sc_name, on_name, engine_name)
    return {"message": "数据引擎已删除"}


# ─── Mapping Analysis ──────────────────────────────────────────────────────────

class AnalyzeMappingRequest(BaseModel):
    onto_input_fields: list[str] = Field(default_factory=list)
    target_input_fields: list[str] = Field(default_factory=list)
    onto_output_fields: list[str] = Field(default_factory=list)
    target_output_fields: list[str] = Field(default_factory=list)


@router.post("/{engine_name}/analyze-mapping")
async def analyze_mapping(ontology_id: str, engine_name: str, body: AnalyzeMappingRequest | None = None):
    body = body or AnalyzeMappingRequest()
    sc_name, on_name = await get_ontology_names(ontology_id)
    data = load_ontology_data(sc_name, on_name)

    de = next((d for d in data.data_engines if d.name == engine_name), None)
    if de is None:
        raise NotFoundError("数据引擎不存在")

    beh = next((b for b in data.behaviors if b.name == de.behavior_name), None)
    if beh is None:
        raise NotFoundError("关联的本体行为不存在")

    from config import MAPPING_ANALYSIS_SYSTEM_PROMPT, MAPPING_ANALYSIS_PROMPT

    prompt = MAPPING_ANALYSIS_PROMPT.format(
        onto_input_fields=json.dumps(body.onto_input_fields, ensure_ascii=False),
        target_input_fields=json.dumps(body.target_input_fields, ensure_ascii=False),
        onto_output_fields=json.dumps(body.onto_output_fields, ensure_ascii=False),
        target_output_fields=json.dumps(body.target_output_fields, ensure_ascii=False),
    )

    try:
        result, stripped = await llm_json(MAPPING_ANALYSIS_SYSTEM_PROMPT, prompt, 0.3)
        if result is None:
            if stripped is None:
                raise NotConfiguredError("未配置 LLM API Key，无法进行智能映射")
            # LLM 返回不可解析：属"分析结果"软失败，保持 200 + status=error 的既有前端契约
            return {"status": "error", "message": f"LLM 返回格式异常: {stripped[:200]}", "issues": []}

        return apply_analysis(sc_name, on_name, de, beh, result, body)
    except DomainError:
        raise
    except Exception as e:
        raise InternalError(f"智能映射失败: {str(e)}")


# ─── Data Engine Call ──────────────────────────────────────────────────────────


@router.post("/{engine_name}/call")
async def call_engine(ontology_id: str, engine_name: str, body: dict):
    """调用目标 MCP 工具（经数据引擎映射）—— 降级转发 data-engine-executor。

    设计器连接测试与 Agent 行为调用走同一执行器（消灭双执行路径）；
    状态码与 detail 原样透传（下游 4xx/5xx 保持错误形态，isError 语义不破坏）。
    """
    from services.runtime_forward import CALL_ENGINE, DATA_ENGINE_EXECUTOR_URL, forward_call
    return await forward_call(
        DATA_ENGINE_EXECUTOR_URL, CALL_ENGINE,
        {"ontology_id": ontology_id, "engine_name": engine_name, "params": body.get("params", {})},
        "data-engine-mcp",
    )
