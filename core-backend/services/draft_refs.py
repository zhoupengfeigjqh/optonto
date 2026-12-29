"""人机定稿引用本体草稿（方案 B）：候选清单、提取、渲染、体量校验与定格快照。

口径与边界：
- 草稿 = 当前本体下 AI 初稿已交付的 ``draft.ttl`` / ``draft.owl``，**未部署**；
- 与 ``ontology_refs``（存量本体硬约束）不同，草稿段明确为「参考建议，非硬约束」，
  冲突时以存量本体与用户已确认内容为准；
- 提取复用 ``services.draft_preview.structure``（rdflib），并附带草稿的原始 CQ 清单，
  不新增解析依赖；
- 创建定稿时由 ``routers/threads`` 调用 ``build_snapshot`` 重新提取并定格，
  草稿后续改名/删除不影响既有定稿（与 spec 010 同语义）。

分层（章程 II）：本模块属领域层，目录与文件读取经 ``draft_store`` 与 ``fs_store``，
不 import fastapi，也不被 routers 直连 repositories。
"""
from __future__ import annotations

from datetime import datetime, timezone
from urllib.parse import unquote

from config import ONTOLOGY_DRAFT_REF_MAX_TOKENS
from errors import InvalidInputError, NotFoundError
from repositories import fs_store as fs
from services import draft_preview, draft_store as store
from services.context_compactor import estimate_tokens
from services.draft_contract import contract

SECTION_HEAD = "=== 本体草稿参考（参考建议，非硬约束）==="
SECTION_TAIL = "=== 本体草稿参考结束 ==="

SKIP_LEGACY = "旧版初稿不支持引用"
SKIP_NOT_READY = "草稿尚未生成完成"
SKIP_NOT_DELIVERABLE = "草稿未生成合规 OWL/TTL 文件"
SKIP_FILE_MISSING = "草稿文件缺失"
SKIP_EMPTY = "草稿暂无可提取内容"

_RULES = (
    "1. 以下内容来自一份尚未部署的 AI 初稿，仅供命名与建模口径**参考**，不是既有约定；"
    "与「存量本体参考」或已确认内容冲突时，以后者与用户裁决为准。\n"
    "2. 可沿用其中语义明确的英文名与中文名，但必须经用户明确确认后才成为定稿内容；"
    "不得把草稿中的待确认项、推断或测试结果当作已确认事实。\n"
    "3. 不得重命名或合并已确认概念与存量本体基线；发现冲突时先向用户指出，不自行取舍。\n"
    "4. 草稿的「原始 CQ」是该初稿的建模目标参考，不等于本次人机定稿已确认的 CQ；"
    "最终 CQ 以人机定稿阶段 0 的确认结果为准，不得把引用草稿视为 CQ 已确认或覆盖已通过。\n"
    "5. 若本次参考包含原始 CQ，则以其为需求基准逐条覆盖，不得随意发散、增删或改写问题；"
    "确需补充或调整时先向用户说明依据并征得确认，不得直接替换。"
)


def _clean(value) -> str:
    """控制字符折叠为单个空格；其余可见字符原样保留（与 ontology_refs._clean 同口径）。"""
    text = "" if value is None else str(value)
    out: list[str] = []
    prev_space = False
    for ch in text:
        if ch in "\r\n\t":
            if not prev_space:
                out.append(" ")
                prev_space = True
            continue
        out.append(ch)
        prev_space = ch == " "
    return "".join(out).strip()


def _local(value) -> str:
    return unquote(_clean(value).rsplit("#", 1)[-1].rsplit("/", 1)[-1])


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _draft_file(oid: str, run_id: str) -> tuple[str, str, str] | None:
    """按优先级返回可读的交付草稿文件 ``(filename, fmt, content)``。"""
    for filename, fmt in (("draft.ttl", "turtle"), ("draft.owl", "xml")):
        content = fs.read_text_if_exists(store.run_dir(oid, run_id) / filename)
        if content and content.strip():
            return filename, fmt, content
    return None


def check_referenceable(status: dict, oid: str, run_id: str) -> tuple[bool, str | None]:
    """候选清单与创建快照共用的可引用判据（避免两套规则漂移）。"""
    if status.get("legacy"):
        return False, SKIP_LEGACY
    if status.get("status") != "succeeded":
        return False, SKIP_NOT_READY
    if not contract.delivery_downloadable(status.get("delivery_status") or ""):
        return False, SKIP_NOT_DELIVERABLE
    if _draft_file(oid, run_id) is None:
        return False, SKIP_FILE_MISSING
    return True, None


def extract_draft_items(text: str, fmt: str = "turtle") -> dict:
    """RDF/XML 或 Turtle 草稿 → 精简概念 / 属性 / 关系 / 约束清单。"""
    graph = draft_preview.structure(text, fmt)
    label_of = {str(node["id"]): _clean(node["label"]) or _local(node["id"])
                for node in graph["nodes"]}
    concepts: list[dict] = []
    for node in graph["nodes"]:
        uri = str(node["id"])
        local = _local(uri)
        label = label_of[uri]
        attributes = [
            {"name": _local(a.get("local_name")), "title": _clean(a.get("label")),
             "range": _clean(a.get("range"))}
            for a in (node.get("dataProperties") or [])
        ]
        concepts.append({
            "name": local, "title": label,
            "attributes": attributes,
            "constraints": [_clean(c) for c in (node.get("constraints") or []) if _clean(c)],
        })
    relations: list[dict] = []
    for edge in graph.get("edges") or []:
        predicate = _clean(edge.get("predicate") or "")
        label = _clean(edge.get("label") or "") or predicate
        if predicate == "subClassOf":
            continue  # 继承关系已体现在概念约束/层次里，不重复列为对象关系
        relations.append({
            "source": label_of.get(str(edge.get("source")), _local(edge.get("source"))),
            "predicate": predicate,
            "label": label,
            "target": label_of.get(str(edge.get("target")), _local(edge.get("target"))),
        })
    return {
        "concepts": concepts,
        "relations": relations,
        "counts": {
            "concepts": len(concepts),
            "attributes": sum(len(c["attributes"]) for c in concepts),
            "relations": len(relations),
            "constraints": sum(len(c["constraints"]) for c in concepts),
        },
    }


def extract_cqs(request: dict | None, status: dict | None) -> list[dict]:
    """草稿的原始 CQ 清单：优先取发起请求中规范化后的问题，缺失时回退状态快照。"""
    raw = (request or {}).get("questions")
    if not isinstance(raw, list) or not raw:
        raw = (status or {}).get("questions") or []
    cqs: list[dict] = []
    for index, item in enumerate(raw, 1):
        if not isinstance(item, dict):
            continue
        text = _clean(item.get("text") or item.get("question") or "")
        if not text:
            continue
        cq_id = _clean(item.get("id") or item.get("original_id") or f"CQ{index}")
        original_id = _clean(item.get("original_id") or "") or cq_id
        cqs.append({"id": cq_id, "original_id": original_id, "text": text})
    return cqs


def is_referenceable(items: dict) -> bool:
    counts = items["counts"]
    return counts["concepts"] > 0 or counts["relations"] > 0 or counts.get("cqs", 0) > 0


def render_prompt_text(entry: dict, snapshot_at: str) -> str:
    """草稿条目 → system prompt 独立参考段；无内容返回空串。"""
    items = entry["items"]
    counts = items["counts"]
    cqs = items.get("cqs") or []
    lines = [
        f"\n\n{SECTION_HEAD}",
        f"本次人机定稿引用了草稿「{_clean(entry['display_name'])}」"
        f"（任务 {_clean(entry['run_id'])}，快照 {snapshot_at}），"
        f"含概念 {counts['concepts']} / 属性 {counts['attributes']} / "
        f"关系 {counts['relations']} / 约束 {counts['constraints']} / "
        f"原始 CQ {len(cqs)}，仅供建模参考：",
        _RULES,
        "",
    ]
    if cqs:
        lines.append("原始 CQ（能力问题，仅作建模目标参考）：")
        for cq in cqs:
            original = cq.get("original_id")
            suffix = f"（原题号 {original}）" if original and original != cq["id"] else ""
            lines.append(f"- {cq['id']}{suffix}：{cq['text']}")
    if items["concepts"]:
        lines.append("概念：")
        for concept in items["concepts"]:
            title = f"（{concept['title']}）" if concept["title"] and concept["title"] != concept["name"] else ""
            lines.append(f"- {concept['name']}{title}")
            for attr in concept["attributes"]:
                attr_title = f"（{attr['title']}）" if attr["title"] and attr["title"] != attr["name"] else ""
                lines.append(f"  - 属性 {attr['name']}{attr_title}: {attr['range'] or '-'}")
            for constraint in concept["constraints"]:
                lines.append(f"  - 约束：{constraint}")
    if items["relations"]:
        lines.append("对象关系：")
        for rel in items["relations"]:
            lines.append(f"- {rel['source']} —{rel['label']}（{rel['predicate']}）→ {rel['target']}")
    lines.append(f"{SECTION_TAIL}\n")
    return "\n".join(lines)


def build_snapshot(oid: str, run_id: str, *, max_tokens: int | None = None) -> dict:
    """草稿引用 → 预检/定格快照（预检与创建共用，保证体量口径一致）。

    失败语义：run 不存在 → 404；草稿不可引用或无有效内容 → 422；
    体量超限不抛异常，以 ``allowed=False`` + ``reason`` 返回。
    """
    limit = ONTOLOGY_DRAFT_REF_MAX_TOKENS if max_tokens is None else max_tokens
    if not store.valid_run_id(run_id):
        raise NotFoundError("本体草稿不存在")
    status = store.read_status(oid, run_id)
    if not status:
        raise NotFoundError("本体草稿不存在")
    ok, reason = check_referenceable(status, oid, run_id)
    if not ok:
        raise InvalidInputError(reason or SKIP_NOT_DELIVERABLE)
    chosen = _draft_file(oid, run_id)
    if chosen is None:
        raise InvalidInputError(SKIP_FILE_MISSING)
    _, fmt, content = chosen
    try:
        items = extract_draft_items(content, fmt)
    except Exception:  # noqa: BLE001 —— 草稿解析失败不得拖垮定稿创建
        raise InvalidInputError("草稿文件无法解析，请重新生成或改选其他草稿") from None
    request = store.read_request(oid, run_id) or {}
    items["cqs"] = extract_cqs(request, status)
    items["counts"]["cqs"] = len(items["cqs"])
    if not is_referenceable(items):
        raise InvalidInputError(SKIP_EMPTY)

    topic = status.get("topic") or request.get("topic") or ""
    created_at = status.get("created_at") or request.get("created_at") or ""
    name = _clean(status.get("name") or request.get("name") or "")
    display_name = store.display_draft_name(name, topic, created_at, run_id)
    entry = {
        "run_id": run_id, "ontology_id": oid,
        "name": name, "display_name": display_name,
        "topic": topic, "created_at": created_at,
        "items": items, "counts": items["counts"],
    }
    snapshot_at = _now_iso()
    prompt_text = render_prompt_text(entry, snapshot_at)
    token_estimate = estimate_tokens(prompt_text)
    fail_reason = None
    if token_estimate > limit:
        fail_reason = f"草稿参考内容约 {token_estimate} tokens，超过上限 {limit}；请精简草稿或改选其他草稿"
    allowed = fail_reason is None
    snapshot = None
    if allowed:
        snapshot = {
            "snapshot_at": snapshot_at,
            "max_tokens": limit,
            "token_estimate": token_estimate,
            "run_id": run_id,
            "name": name,
            "display_name": display_name,
            "created_at": created_at,
            "counts": items["counts"],
            "prompt_text": prompt_text,
        }
    return {
        "allowed": allowed,
        "max_tokens": limit,
        "token_estimate": token_estimate,
        "reason": fail_reason,
        "name": name,
        "display_name": display_name,
        "counts": items["counts"],
        "entry": entry,
        "prompt_text": prompt_text,
        "snapshot": snapshot,
    }


def list_candidates(oid: str) -> dict:
    """当前本体的草稿候选（含 referenceable 与置灰原因）。"""
    entries = []
    for entry in store.read_index(oid):
        run_id = str(entry.get("run_id") or "")
        if not run_id:
            continue
        status = store.read_status(oid, run_id) or entry
        ok, reason = check_referenceable(status, oid, run_id)
        entries.append({
            "run_id": run_id,
            "name": _clean(entry.get("name") or status.get("name") or ""),
            "display_name": entry.get("display_name") or store.display_draft_name(
                entry.get("name"), entry.get("topic"), entry.get("created_at"), run_id),
            "topic": entry.get("topic") or "",
            "created_at": entry.get("created_at") or "",
            "status": entry.get("status") or "",
            "delivery_status": entry.get("delivery_status"),
            "delivery_label": contract.DELIVERY_STATUSES.get(
                entry.get("delivery_status") or "", {}).get("label"),
            "question_count": entry.get("question_count") or 0,
            "parent_run_id": entry.get("parent_run_id"),
            "referenceable": ok,
            "skip_reason": reason,
        })
    return {"candidates": entries}
