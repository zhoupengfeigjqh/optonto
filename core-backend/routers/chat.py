"""人机定稿 API —— 按阶段分片的 SSE 流式定稿问答、需求导出、本体分片生成、结构校验。

系统提示词按线程 ``stage_state`` 当前阶段组装（委托 ``services.stage_prompt``）；
/chat 在生成前校验忙碌互斥与「已开始本阶段对话」，/export 委托 ``services.thread_export``
在写锁内完成校验、写文件与阶段结束标记。

分层（章程 II）：本模块为接口层，只做参数接收、编排与响应组装；
线程与需求文件的读写一律经业务层 ``services.thread_store``（该领域唯一存储出口），
**不直连 repositories**，也不 import 其他 router 的私有函数。
"""

import json
import logging
from datetime import datetime, timedelta, timezone
from typing import AsyncGenerator

from config import (
    LLM_MAX_TOKENS_CHAT,
    LLM_MAX_TOKENS_ONTOLOGY,
    LLM_TIMEOUT_CHAT,
    ONTOLOGY_GENERATE_SYSTEM_PROMPT,
    ONTOLOGY_GENERATE_PROMPT_TEMPLATE,
    VALIDATION_SYSTEM_PROMPT,
    VALIDATION_PROMPT_TEMPLATE,
    TITLE_SUMMARIZE_PROMPT,
)

from fastapi import APIRouter
from fastapi.responses import StreamingResponse

from errors import DomainError, InternalError, InvalidInputError, NotConfiguredError
from llm_utils import build_llm, strip_code_fence
from services import context_compactor, parse_yaml_text, stage_flow, stage_prompt, thread_export, thread_store

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/threads", tags=["人机定稿"])

# 北京时间（固定 +08:00 偏移；不依赖 tzdata，容器内同样可用）
# 仅用于对外展示型时间（如 ontology.yaml 的 metadata.created_at）；
# 内部排序/缓存用的 updated_at 等仍统一用 UTC。
BEIJING_TZ = timezone(timedelta(hours=8))


async def _mock_stream(prompt: str) -> AsyncGenerator[str, None]:
    """Mock streaming response when the LLM dependency is unavailable."""
    import asyncio

    responses = [
        f"收到您的问题：{prompt[:50]}{'...' if len(prompt) > 50 else ''}\n\n",
        "这是一个模拟回复（Mock Response）。\n\n",
        "请检查模型依赖、`config/config.yaml` 的首个模型及 `config/.env` 中对应的密钥。\n\n",
        "当前时间：",
        datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
        "\n\n---\n*这是一条模拟回复*",
    ]
    for chunk in responses:
        yield f"data: {json.dumps({'token': chunk, 'done': False})}\n\n"
        await asyncio.sleep(0.05)
    yield f"data: {json.dumps({'token': '', 'done': True})}\n\n"


def _sse(payload: dict) -> str:
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"


def _compose_system_content(thread: dict, *, grilling: bool, summary_text: str = "") -> str:
    """按线程阶段状态与快照组装系统提示词（委托 ``services.stage_prompt`` 唯一入口）。"""
    refs = thread.get("ontology_refs") or {}
    draft_refs = thread.get("draft_refs") or {}
    return stage_prompt.build_system_prompt(
        thread,
        grilling=grilling,
        summary_text=summary_text,
        ontology_refs_text=str(refs.get("prompt_text") or ""),
        draft_refs_text=str(draft_refs.get("prompt_text") or ""),
    )


async def _langchain_stream(
    llm,
    messages: list,
    *,
    system_content: str,
) -> AsyncGenerator[str, None]:
    """Stream response from LangChain.

    ``system_content`` 由调用方在追加消息前一次构建完成（缺阶段定义时在落盘前即失败）；
    异常以独立 ``error`` 事件下发，**不再伪装成 token**：历史上错误文本会被当作 assistant
    内容落盘，既污染 messages 也会进入后续摘要输入。
    """
    from langchain_core.messages import HumanMessage, AIMessage, SystemMessage

    lc_messages = [SystemMessage(content=system_content)]
    for msg in messages:
        if msg["role"] == "user":
            lc_messages.append(HumanMessage(content=msg["content"]))
        elif msg["role"] == "assistant":
            lc_messages.append(AIMessage(content=msg["content"]))

    try:
        async for chunk in llm.astream(lc_messages):
            if chunk.content:
                yield f"data: {json.dumps({'token': chunk.content, 'done': False})}\n\n"
    except Exception as e:
        yield _sse({"error": str(e), "done": False})
    yield f"data: {json.dumps({'token': '', 'done': True})}\n\n"


@router.post("/{thread_id}/chat")
async def chat(thread_id: str, body: dict):
    """Send a message and get a streaming response."""
    thread, _, _ = thread_store.load_thread(thread_id)

    user_msg = body.get("message", "").strip()
    if not user_msg:
        raise InvalidInputError("消息不能为空")
    grilling = bool(body.get("grilling", False))

    # 阶段门禁（追加消息与生成之前判定）：忙碌 / 未开始本阶段对话 / 阶段定义缺失
    stage_flow.assert_idle(thread_id)
    state = thread["stage_state"]
    if not state["intro_shown"]:
        raise InvalidInputError("请先点击「开始本阶段对话」")
    stage_id = state["current_stage"]
    # 一次构建系统提示词：既在此处验证阶段定义可组装（失败不落消息），也供流式生成复用
    system_content = _compose_system_content(
        thread, grilling=grilling, summary_text=context_compactor.build_view(thread)[1],
    )

    llm = build_llm(max_tokens=LLM_MAX_TOKENS_CHAT, timeout=LLM_TIMEOUT_CHAT)

    # 消息按条追加到磁盘最新内容之上，不整份回写：本请求可能跨越数十秒的流式回复，
    # 期间同一对话其他窗口写入必须保留（见 thread_store.append_messages）。
    # 返回值带稳定 id——流结束时用它回填占位，不依赖「第几条」（并发下会错位）。
    stage_flow.begin_chat(thread_id)
    try:
        added = thread_store.append_messages(thread_id, [
            {"role": "user", "content": user_msg, "stage": stage_id},
            {"role": "assistant", "content": "", "stage": stage_id},
        ])
    except Exception:
        stage_flow.end_chat(thread_id)
        raise
    assistant_id = added[-1]["id"]

    async def generate():
        nonlocal thread, system_content
        collected = ""
        error_text = ""

        try:
            # 流开始前重读：本次 user 与空占位已落盘，视图必须基于磁盘最新内容，
            # 否则手里这份快照（append 之前读的）里没有本轮的提问。
            thread, _, _ = thread_store.load_thread(thread_id)

            if llm is None:
                stream = _mock_stream(user_msg)
            else:
                compacted = False
                # 触发即压缩（约每 30 轮一次）：压缩期间前端显示整理提示，失败自动降级为窗口截断
                plan = context_compactor.plan_compaction(thread)
                if plan:
                    yield _sse({"status": "正在整理更早的对话…", "done": False})
                    result = await context_compactor.compress_thread(thread_id, thread, plan)
                    if result.get("ok"):
                        compacted = True
                        # 压缩只改 context/摘要，不改 messages；重读取到新摘要
                        thread, _, _ = thread_store.load_thread(thread_id)
                        yield _sse({
                            "status": f"已归档前 {result.get('archived_rounds', 0)} 轮对话",
                            "archived_rounds": result.get("archived_rounds", 0),
                            "done": False,
                        })
                    else:
                        yield _sse({"status": "历史整理未完成，本轮按最近对话继续", "done": False})

                view, summary_text = context_compactor.build_view(thread)
                if compacted:
                    # 归档完成：摘要已变化，按新摘要重建系统提示词
                    system_content = _compose_system_content(
                        thread, grilling=grilling, summary_text=summary_text,
                    )
                # 存量本体引用（spec 010）与草稿参考：从**线程顶层**取快照原文，不重新读源本体（FR-016）。
                stream = _langchain_stream(llm, view, system_content=system_content)

            async for chunk in stream:
                yield chunk
                data = chunk.removeprefix("data: ")
                try:
                    payload = json.loads(data)
                    collected += payload.get("token", "")
                    if payload.get("error"):
                        error_text = str(payload["error"])
                except json.JSONDecodeError:
                    pass

            # 按消息 id 回填正文（错误文本不落 messages，改记 last_error）
            thread_store.update_message(thread_id, assistant_id, content=collected)
            if error_text:
                thread_store.patch_thread(thread_id, last_error={
                    "message": error_text,
                    "at": datetime.now(timezone.utc).isoformat(),
                })
            elif thread.get("last_error"):
                # 本轮成功则清掉历史错误，避免刷新后旧错误横幅常驻
                thread_store.patch_thread(thread_id, last_error=None)

            # Auto-set title: summarize first user question via LLM
            # 兼容存量线程标题「新对话」，新建定稿默认「新定稿」
            if thread.get("title") in ("新定稿", "新对话", "") and llm is not None and user_msg:
                try:
                    from langchain_core.messages import HumanMessage, SystemMessage
                    summary = await llm.ainvoke([
                        SystemMessage(content=TITLE_SUMMARIZE_PROMPT),
                        HumanMessage(content=user_msg),
                    ])
                    new_title = summary.content.strip()[:20] or user_msg[:10]
                except Exception:
                    new_title = user_msg[:10]
                thread_store.patch_thread(thread_id, title=new_title)
        finally:
            # 客户端中途断开 / 流式异常：已收到的部分也要落盘，避免留下永远为空的占位。
            # 幂等——正常情况下上面的 update_message 已写入同样内容。
            try:
                thread_store.update_message(thread_id, assistant_id, content=collected)
            finally:
                stage_flow.end_chat(thread_id)

    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/{thread_id}/export")
async def export_thread(thread_id: str, body: dict):
    """导出选中的助手消息为需求文档并结束当前阶段（业务逻辑在 services.thread_export）。

    请求体：``{ontology_name, content, selected_indices, revision}``；响应含
    ``{message, path, filename, stage_state, next_stage}``，不自动推进阶段。
    """
    return thread_export.export_thread(
        thread_id,
        ontology_name=body.get("ontology_name"),
        content=body.get("content"),
        selected_indices=body.get("selected_indices", []),
        revision=body.get("revision"),
    )


@router.post("/{thread_id}/generate-ontology")
async def generate_ontology(thread_id: str, body: dict):
    """Generate a partial ontology yaml from the requirement markdown, and save it
    to the SAME thread directory as the md (同名覆盖), NOT overwrite the ontology."""
    from services import OntologyData, slice_yaml_sections

    thread, sc, onto = thread_store.load_thread(thread_id)
    if not sc or not onto:
        raise InvalidInputError("定稿未关联到本体，无法生成本体文件")

    # 用户勾选的一级目录（顶层节名）；空 = 不限（加载完整模板）
    selected = [s for s in (body.get("sections") or []) if isinstance(s, str) and s.strip()]

    # Read the requirement markdown file
    filename = body.get("filename", "")
    if not filename:
        raise InvalidInputError("请提供需求文件名")
    markdown_content = thread_store.read_requirement_md(thread_id, filename)

    # Read the template（模板缺失 → 500）
    template_content = thread_store.read_template_text()

    # 模板只加载勾选的一级目录（metadata 恒含）：避免模型看到无关节后被诱导生成无关内容
    if selected:
        template_content = slice_yaml_sections(template_content, ["metadata"] + selected)

    # 输出上限必须显式给足：整份 ontology.yaml 被截断会直接导致 YAML 解析失败
    llm = build_llm(max_tokens=LLM_MAX_TOKENS_ONTOLOGY, timeout=LLM_TIMEOUT_CHAT)
    if llm is None:
        raise NotConfiguredError("未配置 LLM API Key，无法自动生成本体")

    from langchain_core.messages import HumanMessage, SystemMessage

    # metadata 的场景/本体名称与 id 取自 ontology.yaml.metadata（身份唯一来源），不交给模型猜测
    created_at = datetime.now(BEIJING_TZ).strftime("%Y-%m-%d %H:%M:%S")
    scenario_id, ontology_id = thread_store.resolve_ids(sc, onto)

    # metadata 已由本端点落盘时统一写入，提示词不再要求模型抄写来源信息（避免双重来源）
    prompt = ONTOLOGY_GENERATE_PROMPT_TEMPLATE.format(
        template_content=template_content,
        markdown_content=markdown_content,
        allowed_sections="、".join(selected) if selected else "不限",
    )

    try:
        response = await llm.ainvoke([
            SystemMessage(content=ONTOLOGY_GENERATE_SYSTEM_PROMPT),
            HumanMessage(content=prompt),
        ])
        yaml_text = response.content.strip()
        # Strip markdown code fences if present
        yaml_text = strip_code_fence(yaml_text)

        # Validate YAML
        parsed = parse_yaml_text(yaml_text)
        if not isinstance(parsed, dict):
            raise ValueError("生成的YAML不是有效的字典结构")

        # Validate structure (OntologyData allows partial: missing top-level sections default to empty)
        ontology_data = OntologyData(**parsed)

        # metadata 结构固化：7 个约定字段，顺序固定；scenario/ontology 名称与 id 取自 ontology.yaml.metadata；移除已废弃的 name
        meta_in = parsed.get("metadata") if isinstance(parsed.get("metadata"), dict) else {}
        ontology_data.metadata = {
            "source_file": str(meta_in.get("source_file") or filename),
            "source_thread": str(meta_in.get("source_thread") or thread.get("title", "")),
            "created_at": str(meta_in.get("created_at") or created_at),
            "scenario_name": sc,
            "scenario_id": scenario_id,
            "ontology_name": onto,
            "ontology_id": ontology_id,
        }

        ontology_dict = ontology_data.model_dump(exclude_none=True)
        # 空节整节省略，不再输出 `functions: []` 这类空列表
        for key in ("concepts", "concept_relations", "object_relations", "functions", "behaviors", "rules",
                    "securities", "data_engines"):
            if not ontology_dict.get(key):
                ontology_dict.pop(key, None)
        # 兜底硬过滤：只保留 metadata + 用户勾选的节，其余一律丢弃。
        # securities / data_engines 由「本体明细」维护、不靠 AI 生成（唯一权威来源 = 设计面保存）；
        # 模型若幻觉输出这两个节或任何未知节，也在此一并丢弃。
        if selected:
            keep = {"metadata", *selected}
            for key in list(ontology_dict):
                if key not in keep:
                    ontology_dict.pop(key)

        # 语义校验闸：提示词是唯一质量防线，但模型未必遵守；这里按保存期同一口径拦截，
        # 避免把「关联概念不存在 / 状态越界 / 返回结构违规」的分片写进磁盘后才发现（400 带原因）。
        # 引用解析需带上同本体、同版本已生成的其他分片：按需求文档分片生成时，
        # 关系/行为/函数/规则分片会合法地引用概念分片（或行为/函数分片）里的定义。
        from services.ontology_generate_guard import validate_generated_ontology

        req_name = filename[:-3] if filename.endswith(".md") else filename
        yaml_filename = f"{req_name}.yaml"
        peer_shards: list[OntologyData] = []
        for raw in thread_store.list_sibling_shard_dicts(thread_id, exclude_yaml=yaml_filename):
            try:
                peer_shards.append(OntologyData(**raw))
            except Exception:
                logger.warning("忽略无法解析的同版本分片: %s", raw.get("metadata"))
        validate_generated_ontology(OntologyData(**ontology_dict), peer_shards)

        # Output to the SAME directory as the md: {本体名}_{内容}.yaml, 同名覆盖
        thread_store.write_generated_yaml(thread_id, yaml_filename, ontology_dict)

        # Update thread status
        thread_store.mark_documented(thread_id)

        return {
            "message": f"已生成 {yaml_filename}",
            "filename": yaml_filename,
            "scenario": sc,
            "ontology": onto,
            "stats": {
                "concepts": len(ontology_data.concepts),
                "concept_relations": len(ontology_data.concept_relations),
                "object_relations": len(ontology_data.object_relations),
                "functions": len(ontology_data.functions),
                "behaviors": len(ontology_data.behaviors),
                "rules": len(ontology_data.rules),
                "securities": len(ontology_data.securities),
                "data_engines": len(ontology_data.data_engines),
            },
        }
    except DomainError:
        # 业务异常原样上抛：领域码本身可区分（入参 400 / 未配置 503 / 下游 5xx），
        # 被兜底包成 500 会让前端把「改输入」和「找运维」混为一谈（章程 VI）
        raise
    except Exception as e:
        raise InternalError(f"生成本体失败: {str(e)}")


@router.post("/{thread_id}/clear")
async def clear_chat(thread_id: str):
    """Clear all messages in a thread but keep the thread."""
    stage_flow.assert_idle(thread_id)
    thread_store.clear_messages(thread_id)
    return {"message": "定稿已清空"}


@router.post("/{thread_id}/validate")
async def validate_analysis(thread_id: str, body: dict):
    """Validate selected analysis content for consistency and logical coherence from ontology perspective."""
    thread, _, _ = thread_store.load_thread(thread_id)

    selected_indices = body.get("selected_indices", [])
    # 所选下标必须指向存在、未删除的助手消息（失效阶段消息已从线程中删除）
    selected_content = thread_store.pick_selected_contents(
        thread.get("messages") or [],
        selected_indices,
        exactly_one=False,
        empty_selection_error="请先选择要验证的助手回复内容",
        invalid_error="所选消息不存在或已删除",
        empty_content_error="选中的内容为空，无法验证",
    )

    analysis_text = "\n\n---\n\n".join(selected_content)

    llm = build_llm(max_tokens=LLM_MAX_TOKENS_ONTOLOGY, timeout=LLM_TIMEOUT_CHAT)
    if llm is None:
        raise NotConfiguredError("未配置 LLM API Key，无法进行验证")

    from langchain_core.messages import HumanMessage, SystemMessage

    prompt = VALIDATION_PROMPT_TEMPLATE.format(analysis_content=analysis_text)

    try:
        response = await llm.ainvoke([
            SystemMessage(content=VALIDATION_SYSTEM_PROMPT),
            HumanMessage(content=prompt),
        ])
        result_text = response.content.strip()
        # 临时保存最新一次分析结果：增量写单字段，避免整份覆盖期间被删/新增的消息
        validate_result = {
            "result": result_text,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }
        thread_store.patch_thread(thread_id, validate_result=validate_result)
        return {"result": result_text}
    except DomainError:
        raise
    except Exception as e:
        raise InternalError(f"验证失败: {str(e)}")
