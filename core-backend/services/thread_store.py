"""需求线程（threads/demand）存储层 —— 该领域**唯一**的文件读写出口。

分层（章程 II）：接口层（``routers.threads`` / ``routers.chat`` / ``routers.stage`` /
``routers.deploy``）一律经本模块，不再直连 ``repositories``；各 router 也不再互相 import 私有函数。
写锁内读-改-写统一入口 ``mutate_thread``（阶段动作与导出复用，异常不改写磁盘）；
``load_thread`` 加载时经 ``stage_state.normalize_thread`` 归一并在变化时原子落盘。

目录布局：``.data/onto_market/{场景名}/{本体名}/versions/threads/{thread_id}/``
（按本体分开保存；不再区分 agent / demand 层级）
- ``.data.json``：线程元数据（id / title / status / version / messages / stage_state / 身份四元组）
- ``{本体名}_{内容}.md``：需求文档（导出产物）
- ``{本体名}_{内容}.yaml``：由该需求生成的本体分片（生成产物；部署时合并）

失败语义：不存在 → ``NotFoundError``（404）；数据损坏/模板缺失 → ``InternalError``（500）；
入参不合法 → ``InvalidInputError``（400）。
"""

import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator, Optional

from errors import InternalError, InvalidInputError, NotFoundError
from prompts import ONTOLOGY_TEMPLATE_YAML
from repositories import fs_store
from repositories.metadata import ontology_identity_by_name
from services import stage_state
from services.message_rounds import round_spans
from version_paths import THREADS_DIR_NAME

# 需求文档保留名：与线程元数据文件冲突
_RESERVED_CONTENT_NAMES = {"data"}


def _market_root() -> Path:
    """本体市场根目录（动态读取 services.ONTO_MARKET_DIR，兼容测试替换目录）。"""
    from services import ONTO_MARKET_DIR
    return ONTO_MARKET_DIR


def _validate_segment(name: str, label: str) -> None:
    """路径片段校验：禁止空值、路径分隔符与相对路径名。"""
    if (not isinstance(name, str) or not name or name in (".", "..")
            or "/" in name or "\\" in name or Path(name).name != name):
        raise InvalidInputError(f"请提供有效{label}")


def threads_root(scenario_name: str, ontology_name: str) -> Path:
    """该本体下全部线程的根目录：onto_market/{场景}/{本体}/versions/threads/。"""
    _validate_segment(scenario_name, "场景名称")
    _validate_segment(ontology_name, "本体名称")
    return _market_root() / scenario_name / ontology_name / "versions" / THREADS_DIR_NAME


def _iter_thread_dir_candidates(thread_id: str) -> Iterator[Path]:
    """按物理布局在全部本体下查找指定 thread_id 的目录（按名称排序，结果稳定）。"""
    try:
        _validate_segment(thread_id, "对话 ID")
    except InvalidInputError:
        return
    root = _market_root()
    for scenario_dir in sorted(fs_store.list_dir(root), key=lambda p: p.name):
        if not scenario_dir.is_dir():
            continue
        for ontology_dir in sorted(fs_store.list_dir(scenario_dir), key=lambda p: p.name):
            if not ontology_dir.is_dir():
                continue
            tdir = ontology_dir / "versions" / THREADS_DIR_NAME / thread_id
            if tdir.is_dir():
                yield tdir


def _iter_market_thread_dirs() -> Iterator[Path]:
    """遍历 onto_market 下全部按本体分目录保存的线程目录。"""
    root = _market_root()
    for scenario_dir in sorted(fs_store.list_dir(root), key=lambda p: p.name):
        if not scenario_dir.is_dir():
            continue
        for ontology_dir in sorted(fs_store.list_dir(scenario_dir), key=lambda p: p.name):
            if not ontology_dir.is_dir():
                continue
            for tdir in sorted(
                fs_store.list_dir(ontology_dir / "versions" / THREADS_DIR_NAME),
                key=lambda p: p.name,
            ):
                if tdir.is_dir():
                    yield tdir


# ─── 目录与线程元数据 ───────────────────────────────────────────────────────────

def thread_dir(thread_id: str, scenario_name: str = "", ontology_name: str = "") -> Path:
    """线程目录。

    给定场景/本体时直接拼出 ``onto_market/{场景}/{本体}/versions/threads/{thread_id}``；
    否则在全部本体下查找该线程（不存在 → 404）。
    """
    if scenario_name and ontology_name:
        return threads_root(scenario_name, ontology_name) / thread_id
    for tdir in _iter_thread_dir_candidates(thread_id):
        return tdir
    raise NotFoundError("对话不存在")


def _thread_path(thread_id: str) -> Path:
    return thread_dir(thread_id) / ".data.json"


def all_thread_dirs(scenario: str = "", ontology: str = "") -> list[tuple[Path, str, str]]:
    """扫描全部需求线程目录，按 updated 时间倒序返回 (目录, 场景名, 本体名)。

    可按场景/本体过滤（过滤依据 = 线程 ``.data.json`` 内记录的名称）。
    """
    results: list[tuple[Path, str, str]] = []
    for tdir in _iter_market_thread_dirs():
        data = fs_store.read_json(tdir / ".data.json")
        if not isinstance(data, dict):
            continue
        sc = data.get("scenario_name", "")
        onto = data.get("ontology_name", "")
        if scenario and sc != scenario:
            continue
        if ontology and onto != ontology:
            continue
        results.append((tdir, sc, onto))
    results.sort(key=lambda item: fs_store.mtime(item[0]), reverse=True)
    return results


def iter_thread_dirs() -> Iterator[Path]:
    """全部需求线程目录（未过滤；生成器）——供部署版本归集等跨线程扫描使用。"""
    yield from _iter_market_thread_dirs()


def read_thread_json(tdir: Path) -> Optional[dict]:
    """读取线程 ``.data.json``（缺失/损坏 → None）。"""
    data = fs_store.read_json(tdir / ".data.json")
    return data if isinstance(data, dict) else None


def find_thread(thread_id: str) -> tuple[Path, str, str]:
    """定位线程：返回 (目录, 场景名, 本体名)；不存在 → 404；元数据损坏 → 500。"""
    for tdir in _iter_thread_dir_candidates(thread_id):
        path = tdir / ".data.json"
        if not fs_store.exists(path):
            continue
        # 文件存在却解析不出内容 = 数据损坏，与「不存在」区分开，避免用 404 掩盖故障
        data = fs_store.read_json(path)
        if not isinstance(data, dict):
            raise InternalError("对话数据损坏")
        return tdir, data.get("scenario_name", ""), data.get("ontology_name", "")
    raise NotFoundError("对话不存在")


def load_thread(thread_id: str) -> tuple[dict, str, str]:
    """读取线程完整数据：返回 (data, 场景名, 本体名)。

    加载时归一阶段状态与消息字段；归一产生变化时立即原子落盘（不改变 updated_at）。
    """
    with _write_lock:
        tdir, sc, onto = find_thread(thread_id)
        data = fs_store.read_json(tdir / ".data.json")
        if not isinstance(data, dict):
            raise InternalError("对话数据损坏")
        data, changed = stage_state.normalize_thread(data)
        if changed:
            fs_store.write_json(tdir / ".data.json", data)
        return data, sc, onto


def save_thread(data: dict) -> None:
    """保存线程数据（要求含场景名与本体名，按本体目录落盘）。"""
    sc = data.get("scenario_name", "")
    onto = data.get("ontology_name", "")
    if not sc or not onto:
        raise InvalidInputError("缺少场景或本体名称")
    thread_id = data.get("id", "")
    _validate_segment(thread_id, "对话 ID")
    fs_store.write_json(threads_root(sc, onto) / thread_id / ".data.json", data)


# ─── 消息级增量写入（并发安全） ─────────────────────────────────────────────────
#
# 为什么需要这一组：``save_thread`` 是「整份覆盖」。调用方若在长耗时操作
# （LLM 流式回复、历史压缩、本体生成）开始时读一份快照、结束时整份写回，
# 期间其他请求追加的消息会被那份旧快照覆盖掉（同一对话开两个窗口即复现，
# 且流式回复只写回自己那一条，不涉及他人消息）。
# 因此凡是「跨越 await 的写入」一律改为按条 / 按字段增量写：
# 锁内重新读盘 → 只改目标字段 → 原子写回。
#
# 锁的边界（章程 VI：并发须有控制）：进程内 ``RLock``，对应 uvicorn 单 worker
# 的部署形态（Dockerfile 的 CMD 未指定 ``--workers``）。若将来改为多 worker，
# 需替换为跨进程文件锁——本模块是唯一改动点。

_write_lock = threading.RLock()


def mutate_thread(thread_id: str, mutator) -> object:
    """写锁内「读取归一 → 调 mutator → 有变化才写回」；异常不改写磁盘。

    ``mutator(thread) -> (result, changed)``：在锁内原地修改线程字典，返回结果与是否变更；
    幂等重放等无变化场景返回 ``changed=False``，不写盘（避免 updated_at 与磁盘抖动）。
    """
    with _write_lock:
        data, _, _ = load_thread(thread_id)
        result, changed = mutator(data)
        if changed:
            data["updated_at"] = datetime.now(timezone.utc).isoformat()
            save_thread(data)
        return result


def append_messages(thread_id: str, messages: list[dict]) -> list[dict]:
    """追加若干条消息并落盘；返回**新增**的条目（已补 ``id`` 与 ``timestamp``）。

    与 ``save_thread`` 的区别：本函数在锁内重新读取磁盘最新内容后追加，
    不覆盖同期其他请求写入的消息。``id`` 是消息的稳定标识——流式回复
    结束时用它定位自己那条占位消息，不依赖「第几条」（并发下会错位）。
    """
    with _write_lock:
        data, _, _ = load_thread(thread_id)
        now = datetime.now(timezone.utc).isoformat()
        bucket = data.setdefault("messages", [])
        added: list[dict] = []
        for raw in messages:
            item = dict(raw)
            item.setdefault("id", uuid.uuid4().hex)
            item.setdefault("timestamp", now)
            bucket.append(item)
            added.append(item)
        data["updated_at"] = now
        save_thread(data)
        return added


def update_message(thread_id: str, message_id: str, **fields) -> dict:
    """按 ``id`` 更新单条消息（锁内读-改-写）；消息不存在 → 404。"""
    with _write_lock:
        data, _, _ = load_thread(thread_id)
        for msg in data.get("messages") or []:
            if isinstance(msg, dict) and msg.get("id") == message_id:
                msg.update(fields)
                data["updated_at"] = datetime.now(timezone.utc).isoformat()
                save_thread(data)
                return msg
        raise NotFoundError("消息不存在")


def patch_thread(thread_id: str, **fields) -> dict:
    """只更新线程顶层指定字段（锁内读-改-写），不触碰 ``messages`` 与其他字段。"""
    with _write_lock:
        data, _, _ = load_thread(thread_id)
        data.update(fields)
        data["updated_at"] = datetime.now(timezone.utc).isoformat()
        save_thread(data)
        return data


def delete_thread_dir(thread_id: str) -> None:
    """删除线程目录及其全部内容（不存在 → 404）。"""
    tdir, _, _ = find_thread(thread_id)
    fs_store.delete_tree(tdir)


def resolve_ids(scenario_name: str, ontology_name: str) -> tuple[Optional[str], Optional[str]]:
    """构建线程通过注册表解析待构建工作区；已有本体只使用可信的 YAML 身份。"""
    try:
        ident = ontology_identity_by_name(scenario_name, ontology_name)
        if not ident:
            return None, None
        return ident["scenario_id"], ident["ontology_id"]      # 已是数字字符串（"1"）
    except Exception:
        return None, None


def next_thread_version(scenario_name: str, ontology_name: str) -> str:
    from services.ontology_versions import stored_versions, version_number
    for name in (scenario_name, ontology_name):
        if not name or name in (".", "..") or Path(name).name != name or "\\" in name:
            raise InvalidInputError("请提供有效场景和本体名称")
    versions = stored_versions(scenario_name, ontology_name)
    versions.extend(t["version"] for t in list_threads(scenario_name, ontology_name))
    if not versions:
        return "v1.0"
    major, minor = max([(1, 0)] + [version_number(str(v)) for v in versions])
    return f"v{major}.{minor + 1}"


def create_versioned_thread(*, title: str, scenario_name: str, ontology_name: str,
                            ontology_refs: Optional[dict] = None,
                            draft_refs: Optional[dict] = None) -> dict:
    """扫描和保存共用跨进程锁，未导出文档的定稿也占用版本号。"""
    # 锁按本体隔离：不同本体的定稿版本分配互不阻塞，同一本体保持串行
    threads_dir = fs_store.ensure_dir(threads_root(scenario_name, ontology_name))
    with fs_store.publication_lock(threads_dir):
        version = next_thread_version(scenario_name, ontology_name)
        return create_thread(title=title, scenario_name=scenario_name, ontology_name=ontology_name,
                             version=version, ontology_refs=ontology_refs, draft_refs=draft_refs)


def create_thread(*, title: str, scenario_name: str, ontology_name: str, version: str,
                  ontology_refs: Optional[dict] = None,
                  draft_refs: Optional[dict] = None) -> dict:
    """新建线程（校验入参 → 落盘 → 返回线程对象）。

    ``ontology_refs``（spec 010）：存量本体引用快照，由 ``services.ontology_refs.build_snapshot``
    生成并已校验；``draft_refs``（方案 B）：本体草稿参考快照，由 ``services.draft_refs.build_snapshot``
    生成并已校验；二者为 ``None``/空时**不写对应键**——保证未选引用时线程 JSON 与改动前逐字节一致。
    """
    if not version:
        raise InvalidInputError("请提供版本号(version)")
    if not scenario_name or not ontology_name:
        raise InvalidInputError("请提供场景名称(scenario_name)和本体名称(ontology_name)")
    now = datetime.now(timezone.utc).isoformat()
    scenario_id, ontology_id = resolve_ids(scenario_name, ontology_name)
    thread = {
        "id": str(uuid.uuid4()),
        "title": title,
        "status": "exploring",
        "version": version,
        "created_at": now,
        "updated_at": now,
        "messages": [],
        "stage_state": stage_state.initial_state(),
        "scenario_name": scenario_name,
        "scenario_id": scenario_id,
        "ontology_name": ontology_name,
        "ontology_id": ontology_id,
    }
    if ontology_refs:
        thread["ontology_refs"] = ontology_refs
    if draft_refs:
        thread["draft_refs"] = draft_refs
    save_thread(thread)
    return thread


def list_threads(scenario: str = "", ontology: str = "") -> list[dict]:
    """线程列表（对外视图）：旧线程缺 id 时按名称从 ontology.yaml.metadata 解析兜底。"""
    threads: list[dict] = []
    for tdir, sc_name, onto_name in all_thread_dirs(scenario, ontology):
        data = fs_store.read_json(tdir / ".data.json")
        if not isinstance(data, dict):
            continue
        scenario_id = data.get("scenario_id")
        ontology_id = data.get("ontology_id")
        if scenario_id is None or ontology_id is None:
            sid, oid = resolve_ids(sc_name, onto_name)
            scenario_id = scenario_id if scenario_id is not None else sid
            ontology_id = ontology_id if ontology_id is not None else oid
        threads.append({
            "id": data["id"],
            "title": data.get("title", ""),
            "status": data.get("status", "exploring"),
            "version": data.get("version", ""),
            "created_at": data.get("created_at", ""),
            "updated_at": data.get("updated_at", ""),
            "scenario_name": sc_name,
            "scenario_id": scenario_id,
            "ontology_name": onto_name,
            "ontology_id": ontology_id,
        })
    threads.sort(key=lambda t: t["updated_at"], reverse=True)
    return threads


def _ensure_message_ids(thread_id: str) -> tuple[dict, str, str]:
    """旧线程消息缺少稳定 id 时回填并落盘（不改变 updated_at，避免列表排序跳动）。"""
    with _write_lock:
        data, sc, onto = load_thread(thread_id)
        changed = False
        for msg in data.get("messages") or []:
            if isinstance(msg, dict) and not msg.get("id"):
                msg["id"] = uuid.uuid4().hex
                changed = True
        if changed:
            save_thread(data)
        return data, sc, onto


def get_thread(thread_id: str, scenario: str = "", ontology: str = "") -> dict:
    """线程详情；给定场景/本体时校验归属（不符 → 404）；旧线程补 id。"""
    data, sc, onto = load_thread(thread_id)
    if scenario and sc != scenario:
        raise NotFoundError("对话不存在")
    if ontology and onto != ontology:
        raise NotFoundError("对话不存在")
    if any(isinstance(m, dict) and not m.get("id") for m in data.get("messages") or []):
        data, sc, onto = _ensure_message_ids(thread_id)
    data["scenario_name"] = sc
    data["ontology_name"] = onto
    if "scenario_id" not in data or "ontology_id" not in data:
        sid, oid = resolve_ids(sc, onto)
        data["scenario_id"] = data.get("scenario_id", sid)
        data["ontology_id"] = data.get("ontology_id", oid)
    return data


def update_thread(thread_id: str, *, title=None, status=None) -> dict:
    """更新线程标题/状态（None = 不改）。"""
    with _write_lock:
        data, _, _ = load_thread(thread_id)
        if title is not None:
            data["title"] = title
        if status is not None:
            data["status"] = status
        data["updated_at"] = datetime.now(timezone.utc).isoformat()
        save_thread(data)
        return data


def pick_selected_contents(
    messages: list,
    selected_indices,
    *,
    exactly_one: bool,
    empty_selection_error: str,
    invalid_error: str,
    empty_content_error: str,
) -> list[str]:
    """校验选中消息下标（存在、未软删、助手角色）并返回正文列表（供 /validate 与 /export 共用）。"""
    if not isinstance(selected_indices, list) or not selected_indices:
        raise InvalidInputError(empty_selection_error)
    if exactly_one and len(selected_indices) != 1:
        raise InvalidInputError(empty_selection_error)
    contents: list[str] = []
    for idx in selected_indices:
        if (not isinstance(idx, int) or isinstance(idx, bool)
                or idx < 0 or idx >= len(messages)):
            raise InvalidInputError(invalid_error)
        msg = messages[idx]
        if (not isinstance(msg, dict) or msg.get("role") != "assistant"
                or msg.get("deleted_at")):
            raise InvalidInputError(invalid_error)
        content = str(msg.get("content") or "").strip()
        if content:
            contents.append(content)
    if not contents:
        raise InvalidInputError(empty_content_error)
    return contents


def delete_round(thread_id: str, message_id: str) -> dict:
    """软删除指定消息所在的一整轮对话，返回更新后的线程完整数据。

    规则（spec 017）：
    - 轮 = 目标消息所在区间（目标消息之前最近一条可用 user 消息起，至下一条可用 user 之前），
      与上下文压缩共用 ``services.message_rounds.round_spans`` 同源口径；
    - 只打 ``deleted_at`` 标记、不删数组元素，保证 ``/export`` ``/validate`` 的
      ``selected_indices`` 下标基准不漂移；
    - 已归档轮次（起始下标 < ``context.covered_until``）禁止删除，避免摘要残留原文内容；
    - 清理 ``validate_result``（可能基于被删轮内容生成）；
    - 消息不存在或已删除 → 404；消息不属于任何轮次 → 400。
    """
    with _write_lock:
        data, _, _ = load_thread(thread_id)
        messages = data.get("messages") or []
        target_idx = next(
            (i for i, m in enumerate(messages) if isinstance(m, dict) and m.get("id") == message_id),
            None,
        )
        if target_idx is None or messages[target_idx].get("deleted_at"):
            raise NotFoundError("消息不存在或已删除")
        span = next(((s, e) for s, e in round_spans(messages) if s <= target_idx < e), None)
        if span is None:
            raise InvalidInputError("该消息不属于任何对话轮次")
        start, end = span
        try:
            covered = int((data.get("context") or {}).get("covered_until") or 0)
        except (TypeError, ValueError):
            covered = 0
        if start < covered:
            raise InvalidInputError("已归档的对话轮次不支持删除")
        now = datetime.now(timezone.utc).isoformat()
        for msg in messages[start:end]:
            if isinstance(msg, dict):
                msg["deleted_at"] = now
        data.pop("validate_result", None)
        data["updated_at"] = now
        save_thread(data)
        return data


def clear_messages(thread_id: str) -> None:
    """清空线程消息但保留线程本身。

    上下文摘要与要素清单必须同时清掉：否则「清空对话」后模型仍能从摘要里读到旧内容，
    属于数据一致性问题（摘要只是 messages 的派生物，不能比原文活得更久）。
    最近一次验证结果同样基于旧消息，一并与删除轮次同口径清掉。
    """
    with _write_lock:
        data, _, _ = load_thread(thread_id)
        data["messages"] = []
        data.pop("context", None)
        data.pop("digest", None)
        data.pop("validate_result", None)
        data["updated_at"] = datetime.now(timezone.utc).isoformat()
        save_thread(data)


def mark_documented(thread_id: str) -> None:
    """标记线程为「已出文档」并落盘（导出/生成本体后调用）。

    收 ``thread_id`` 而非线程字典：调用方通常持有一份跨越 LLM 调用的旧快照，
    整份写回会覆盖期间追加的消息，故在此锁内重读后只改 status。
    """
    with _write_lock:
        data, _, _ = load_thread(thread_id)
        data["status"] = "documented"
        data["updated_at"] = datetime.now(timezone.utc).isoformat()
        save_thread(data)


# ─── 本体模板 ───────────────────────────────────────────────────────────────────

def read_template_text() -> str:
    """读取本体 YAML 模板全文（内嵌于提示词模块，不再读取 .data 文件）。"""
    return ONTOLOGY_TEMPLATE_YAML


def template_sections() -> list[str]:
    """模板的一级目录名（供前端「本体生成」勾选范围，动态解析而非硬编码）。"""
    from services import split_yaml_top_sections  # 延迟导入：避免与 services 包初始化顺序耦合

    return [key for key, _ in split_yaml_top_sections(read_template_text())]


# ─── 需求文件（md / yaml 分片） ─────────────────────────────────────────────────

def yaml_source_map(tdir: Path) -> dict[str, str]:
    """线程目录内 yaml → {yaml 文件名: metadata.source_file}（解析失败/无 metadata 记空串）。"""
    mapping: dict[str, str] = {}
    for y in fs_store.list_files(tdir, "*.yaml"):
        raw = fs_store.read_yaml(y)
        source_file = ""
        if isinstance(raw, dict):
            meta = raw.get("metadata")
            if isinstance(meta, dict):
                source_file = str(meta.get("source_file") or "")
        mapping[y.name] = source_file
    return mapping


def match_ontology_yaml(tdir: Path, req_name: str, filename: str, source_map: dict[str, str]) -> str:
    """该需求 md 对应的本体 yaml 是否已生成，返回匹配的 yaml 文件名（无则空串）。

    两级判定：① 同名优先（``{req_name}.yaml``）；② ``metadata.source_file`` 回退。
    两条都不中即视为未生成。
    """
    same_name = f"{req_name}.yaml"
    if fs_store.exists(tdir / same_name):
        return same_name
    for yaml_name, source_file in source_map.items():
        if source_file == filename:
            return yaml_name
    return ""


def list_md_files(tdir: Path) -> list[Path]:
    """线程目录内的需求文档（*.md）。"""
    return fs_store.list_files(tdir, "*.md")


def read_yaml_dict(path: Path) -> dict:
    """读取分片 yaml 为 dict（非 dict / 空文件 → 空 dict）。"""
    raw = fs_store.read_yaml(path)
    return raw if isinstance(raw, dict) else {}


def read_requirement_md(thread_id: str, filename: str) -> str:
    """读取需求文档内容（不存在 → 404）。"""
    tdir, _, _ = find_thread(thread_id)
    path = tdir / filename
    if not fs_store.exists(path):
        raise NotFoundError("需求文件不存在")
    return fs_store.read_text(path)


def write_requirement_md(thread_id: str, filename: str, content: str) -> Path:
    """写入需求文档（同名覆盖），返回文件路径。"""
    tdir, _, _ = find_thread(thread_id)
    path = tdir / filename
    fs_store.write_text(path, content)
    return path


def get_requirement_file(thread_id: str, filename: str) -> dict:
    """需求文档读取视图（不存在 → 404）。"""
    tdir, _, _ = find_thread(thread_id)
    path = tdir / filename
    if not fs_store.exists(path):
        raise NotFoundError("文件不存在")
    return {"content": fs_store.read_text(path), "filename": filename, "thread_id": thread_id}


def save_requirement_file(thread_id: str, filename: str, content: str) -> None:
    """保存需求文档（同名覆盖）。"""
    tdir, _, _ = find_thread(thread_id)
    fs_store.write_text(tdir / filename, content)


def _remove_doc_files(tdir: Path, filename: str) -> None:
    """删除需求 md 及同名本体分片 yaml（若存在）；文件缺失不报错。"""
    if filename.endswith(".md"):
        fs_store.delete_file(tdir / f"{filename[:-3]}.yaml")
    fs_store.delete_file(tdir / filename)


def delete_requirement_file(thread_id: str, filename: str) -> None:
    """删除需求文档，并连带删除同目录下由它生成的本体 yaml（若存在）。

    不再连带删除本体目录（原逻辑会按 source_file 删掉整个 onto_market 本体，过于危险，已移除）。
    """
    tdir, _, _ = find_thread(thread_id)
    path = tdir / filename
    if not fs_store.exists(path):
        raise NotFoundError("文件不存在")
    _remove_doc_files(tdir, filename)


def delete_stage_doc(thread_id: str, filename: str) -> None:
    """删除阶段导出文档及同名本体 yaml（幂等：文件缺失不报错）。"""
    if not filename or "/" in filename or "\\" in filename or Path(filename).name != filename:
        return
    tdir, _, _ = find_thread(thread_id)
    _remove_doc_files(tdir, filename)


def delete_requirement_md_quietly(thread_id: str, filename: str) -> None:
    """只删除线程目录内的需求 md（幂等：文件缺失不报错；供导出失败回滚使用）。"""
    if not filename or "/" in filename or "\\" in filename or Path(filename).name != filename:
        return
    tdir, _, _ = find_thread(thread_id)
    fs_store.delete_file(tdir / filename)


def write_generated_yaml(thread_id: str, yaml_filename: str, doc: dict) -> Path:
    """写入由需求生成的本体分片 yaml（同名覆盖）。"""
    tdir, _, _ = find_thread(thread_id)
    path = tdir / yaml_filename
    fs_store.write_yaml(path, doc)
    return path


def list_sibling_shard_dicts(thread_id: str, exclude_yaml: str = "") -> list[dict]:
    """读取同场景/同本体/同版本下其他已生成分片的 yaml 字典。

    用于生成期语义校验的引用解析（如关系分片引用概念分片里的概念/属性）。
    匹配口径与部署合并一致：只认「需求 md 对应的 yaml」（同名优先 + source_file 回退）；
    排除当前即将被覆盖的同名 yaml，避免拿旧内容自证。
    版本号缺失时只在当前线程目录内取兄弟分片，不跨线程猜测。
    """
    data, sc, onto = load_thread(thread_id)
    version = (data.get("version") or "").strip()
    current_dir = thread_dir(thread_id)
    shards: list[dict] = []
    for tdir in iter_thread_dirs():
        tdata = read_thread_json(tdir)
        if not tdata:
            continue
        if tdata.get("ontology_name") != onto or tdata.get("scenario_name") != sc:
            continue
        if version:
            if (tdata.get("version") or "").strip() != version:
                continue
        elif tdir != current_dir:
            continue

        source_map = yaml_source_map(tdir)
        for md in list_md_files(tdir):
            req_name = md.name[:-3]
            matched = match_ontology_yaml(tdir, req_name, md.name, source_map)
            if not matched:
                continue
            if tdir == current_dir and matched == exclude_yaml:
                continue
            raw = read_yaml_dict(tdir / matched)
            if raw:
                shards.append(raw)
    return shards


def list_requirements(scenario: str = "", ontology: str = "") -> list[dict]:
    """需求文档列表（跨线程扫描 md；``has_ontology`` 实时推导，无持久化状态）。"""
    items: list[dict] = []
    for tdir, sc_name, onto_name in all_thread_dirs(scenario, ontology):
        thread_id = tdir.name
        thread_data = fs_store.read_json(tdir / ".data.json")
        source_map = yaml_source_map(tdir)

        for f in list_md_files(tdir):
            stat = f.stat()
            filename = f.name
            req_name = filename[:-3]

            # 按最后一个 _ 拆分为 本体名_内容；无 _ 的旧文件回退为本体名=线程所属本体、内容=文件名
            if "_" in req_name:
                doc_onto, _, doc_content = req_name.rpartition("_")
            else:
                doc_onto, doc_content = onto_name, req_name

            matched_yaml = match_ontology_yaml(tdir, req_name, filename, source_map)
            version = thread_data.get("version", "") if thread_data else ""

            items.append({
                "filename": filename,
                "req_name": req_name,
                "onto_name": doc_onto,
                "content_name": doc_content,
                "version": version,
                "thread_id": thread_id,
                "thread_title": thread_data.get("title", "") if thread_data else "",
                "created_at": datetime.fromtimestamp(stat.st_ctime, tz=timezone.utc).isoformat(),
                "updated_at": datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).isoformat(),
                "has_ontology": bool(matched_yaml),
                "ontology_file": matched_yaml,
                "scenario_name": sc_name,
                "ontology_name": onto_name,
            })
    items.sort(key=lambda i: i["updated_at"], reverse=True)
    return items


def build_export_doc_name(ontology_name: str, content: str) -> str:
    """校验并组装需求文档名 ``{本体名}_{内容}``（非法 → 400）。"""
    doc_name = f"{ontology_name}_{content}"
    if "/" in doc_name or "\\" in doc_name or doc_name in {".", ".."}:
        raise InvalidInputError("本体名或内容包含非法字符")
    if content.lower() in _RESERVED_CONTENT_NAMES:
        raise InvalidInputError("内容不能使用保留名 data（与线程元数据冲突）")
    if len(doc_name) > 120:
        raise InvalidInputError("本体名+内容过长（超过120字符）")
    return doc_name
