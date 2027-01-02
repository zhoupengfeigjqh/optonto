"""人机定稿线程 API（本体定稿链路）—— 定稿会话与需求文档。

线程详情恒返回服务端归一后的 ``stage_state`` 与 11 项 ``stages`` 阶段元数据
（阶段顺序与文案唯一来源 ``prompts.stages``）；阶段动作见 ``routers.stage``。

分层（章程 II）：本模块为接口层，只做参数接收与响应组装；
所有文件读写与领域规则经业务层 ``services.thread_store``（该领域唯一存储出口），
**不直连 repositories**，也不再从其他 router 借私有函数。
"""

from fastapi import APIRouter, Body

from errors import InvalidInputError
from prompts.stages import serialize_stage_definitions
from services import draft_refs, ontology_refs, stage_flow, thread_store

router = APIRouter(prefix="/api/threads", tags=["人机定稿"])


@router.get("/ontology-template/sections")
async def list_ontology_template_sections():
    """返回本体模板的一级目录名，供「本体生成」勾选模板加载范围。

    动态解析而非前端硬编码：模板增删节时前端选项自动同步。
    """
    return {"sections": thread_store.template_sections()}


@router.get("/next-version")
def preview_thread_version(scenario: str, ontology: str):
    """预览下一个定稿版本，不占用版本号。"""
    return {"version": thread_store.next_thread_version(scenario, ontology)}


@router.get("")
async def list_threads(scenario: str = "", ontology: str = ""):
    """列出线程（可按场景/本体过滤）。"""
    return thread_store.list_threads(scenario, ontology)


@router.post("", status_code=201)
async def create_thread(body: dict):
    """在指定本体下新建定稿线程；可选引用存量本体（spec 010）与本体草稿（方案 B）。

    引用快照在**此处重新生成并校验**（不信任前端预检结果）：失败不落盘、不留目录。
    预检只用于交互提示，创建才是权威校验点。
    """
    scenario_name = body.get("scenario_name", "")
    ontology_name = body.get("ontology_name", "")
    snapshot = None
    refs_input = body.get("ontology_refs")
    if refs_input:
        result = ontology_refs.build_snapshot(refs_input)
        for entry in result["entries"]:
            if entry["scenario_name"] == scenario_name and entry["ontology_name"] == ontology_name:
                raise InvalidInputError("不能引用当前定稿所属的本体")
        if not result["allowed"]:
            raise InvalidInputError(result["reason"])
        snapshot = result["snapshot"]

    draft_snapshot = None
    draft_input = body.get("draft_ref")
    if draft_input:
        if not isinstance(draft_input, dict):
            raise InvalidInputError("草稿引用参数不合法")
        _, oid = thread_store.resolve_ids(scenario_name, ontology_name)
        if oid is None or str(draft_input.get("ontology_id") or "") != str(oid):
            raise InvalidInputError("只能引用当前本体下的草稿")
        result = draft_refs.build_snapshot(str(oid), str(draft_input.get("run_id") or ""))
        if not result["allowed"]:
            raise InvalidInputError(result["reason"])
        draft_snapshot = result["snapshot"]

    return thread_store.create_versioned_thread(
        title=body.get("title", "新定稿"),
        scenario_name=scenario_name,
        ontology_name=ontology_name,
        ontology_refs=snapshot,
        draft_refs=draft_snapshot,
    )


@router.get("/{thread_id}")
async def get_thread(thread_id: str, scenario: str = "", ontology: str = ""):
    """线程详情（含全部消息）；给定场景/本体时校验归属。

    响应附带归一后的 ``stage_state`` 与 11 项 ``stages`` 元数据（前端不硬编码阶段文案）。
    """
    thread = thread_store.get_thread(thread_id, scenario, ontology)
    thread["stages"] = serialize_stage_definitions()
    return thread


@router.delete("/{thread_id}")
async def delete_thread(thread_id: str):
    """删除线程目录及其全部内容。"""
    thread_store.delete_thread_dir(thread_id)
    return {"message": "定稿已删除"}


@router.delete("/{thread_id}/messages/{message_id}")
async def delete_round(thread_id: str, message_id: str):
    """软删除该消息所在的一整轮对话（不再进入后续模型上下文），返回更新后的线程详情。"""
    stage_flow.assert_idle(thread_id)
    return thread_store.delete_round(thread_id, message_id)


@router.put("/{thread_id}")
async def update_thread(thread_id: str, body: dict = Body(default={})):
    """更新线程标题或状态。"""
    return thread_store.update_thread(
        thread_id,
        title=body.get("title") if body.get("title") is not None else None,
        status=body.get("status") if body.get("status") is not None else None,
    )


@router.get("/requirements/list")
async def list_requirements(scenario: str = "", ontology: str = ""):
    """跨线程扫描需求文档；``has_ontology`` 为实时推导（同名 yaml 或 metadata.source_file 命中）。"""
    return thread_store.list_requirements(scenario, ontology)


@router.get("/{thread_id}/requirements/{filename}")
async def get_requirement_file(thread_id: str, filename: str):
    """读取需求文档内容。"""
    return thread_store.get_requirement_file(thread_id, filename)


@router.put("/{thread_id}/requirements/{filename}")
async def save_requirement_file(thread_id: str, filename: str, body: dict):
    """保存/覆盖需求文档。"""
    thread_store.save_requirement_file(thread_id, filename, body.get("content", ""))
    return {"message": "文件已保存"}


@router.delete("/{thread_id}/requirements/{filename}")
async def delete_requirement_file(thread_id: str, filename: str):
    """删除需求文档及其生成的同名本体分片 yaml（若存在）。"""
    thread_store.delete_requirement_file(thread_id, filename)
    return {"message": "文件已删除"}
