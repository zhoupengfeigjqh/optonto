"""AI 初稿引擎执行载荷构建（模型配置、模式开关、父任务复用产物与恢复标记）。"""
from __future__ import annotations

from repositories import fs_store as fs
from services import draft_model, draft_store as store

REUSE_FILES = (
    "atoms.json", "cq_terms.json", "cq_identified_terms.json",
    "cq_refined_terms.json", "axiom.json", "answer.json", "tests.json",
)
REUSE_KEYS = ("atomize_version", "input_fingerprint", "base_uri", "provider", "model", "mode", "options")


def _reuse_files(oid: str, parent_run_id: str) -> dict[str, str]:
    files: dict[str, str] = {}
    if not parent_run_id or not store.valid_run_id(parent_run_id):
        return files
    parent_dir = store.run_dir(oid, parent_run_id)
    for name in REUSE_FILES:
        content = fs.read_text_if_exists(parent_dir / name)
        if content:
            files[name] = content
    return files


def _review_context(request):
    """只有需要重新理解业务语义的回答才使抽取缓存失效。"""
    context = {}
    for d in request.get("decisions") or []:
        rule = d.get("review_rule") or {}
        choice = d.get("choice")
        note = d.get("supplement", "").strip()
        if not rule or choice in ("uncertain", "review"):
            continue
        semantic = rule.get("answer_type") in ("semantic", "open") or (
            rule.get("kind") == "clarification" and not rule.get("target"))
        if not semantic and not note:
            continue
        label = (rule.get("choice_labels") or {}).get(choice, "")
        line = f"{rule.get('question', '')} → {label} {note}".strip()
        context.setdefault(d["question_id"], []).append(line)
    return context


def build_payload(oid: str, run_id: str, request: dict, *, resume: bool) -> dict:
    provider = request.get("provider") or "online"
    resolved = draft_model.resolve_provider(provider)
    reuse_source = request.get("parent_run_id") or ""
    reuse = {}
    context = _review_context(request)
    if reuse_source and store.valid_run_id(reuse_source):
        parent = store.read_request(oid, reuse_source) or {}
        status = store.read_status(oid, reuse_source) or {}
        compatible = (
            status.get("status") == "succeeded" and bool(parent.get("input_fingerprint"))
            and context == _review_context(parent)
            and all(parent.get(k) == request.get(k) for k in REUSE_KEYS)
            and (parent.get("claro_lang") or "zh") == (request.get("claro_lang") or "zh")
        )
        files = _reuse_files(oid, reuse_source) if compatible else {}
        if all(name in files for name in REUSE_FILES):
            reuse = {"source_run_id": reuse_source, "files": files}
    # 编辑问题只复用拆解，不继承原稿附件、业务决定或后续建模结果。
    revision = None
    if reuse:
        parent_exclusions = {
            str(item.get("signature")) for item in (parent.get("exclusions") or [])
            if isinstance(item, dict) and item.get("signature")
        }
        requested_exclusions = {
            str(item.get("signature")) for item in (request.get("exclusions") or [])
            if isinstance(item, dict) and item.get("signature")
        }
        if requested_exclusions - parent_exclusions:
            revision = {"kind": "exclusions", "source_run_id": reuse["source_run_id"]}
    source = reuse_source or request.get("atom_source_id")
    previous = {}
    if not reuse and source and store.valid_run_id(source):
        status = store.read_status(oid, source) or {}
        if status.get("status") == "succeeded":
            saved = fs.read_json(store.run_dir(oid, source) / "atoms.json") or {}
            if isinstance(saved, dict) and saved.get("input_keys"):
                previous = saved
    return {
        "previous_atoms": previous,
        "run_id": run_id, "base_uri": request.get("base_uri") or "",
        "mode": request.get("mode") or "standard", "options": request.get("options") or {},
        "claro_lang": request.get("claro_lang") or "zh",
        "provider": provider, "model": resolved["model"],
        "model_config": {"base_url": resolved["base_url"], "api_key": resolved["api_key"]},
        "questions": request.get("questions") or [],
        "aux": request.get("aux") or {},
        "aux_info": request.get("aux_info") or {},
        "review_context": context,
        "decisions": request.get("decisions") or [],
        "exclusions": request.get("exclusions") or [],
        "revision": revision,
        "parent_run_id": request.get("parent_run_id"),
        "reuse": reuse, "resume": bool(resume),
        "input_fingerprint": request.get("input_fingerprint") or "",
    }
