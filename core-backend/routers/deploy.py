"""本体部署 API：版本合并预览 + 部署到 onto_market。

版本语义：以对话创建时自动分配的版本号（.data.json 中的 version 字段）为准。
同一版本下的所有已生成 yaml（含 metadata.source_file 回退匹配到的）合并为该版本的完整本体。
合并只发生在部署时的内存里，需求侧分片文件保持不动（单一事实来源）。

功能：
- 本体合并：将 thread 分片合并后输出到 versions/{version}/ 三个 yaml 文件
- 版本预览：从 ontology_versions 读取已存档版本，或从 thread 合并预览
- 部署：原子切换当前版本指针

分层（章程 II）：本模块为接口层；线程分片读写经 ``services.thread_store``，
本体文件读写经 ``services``（本体领域存储出口），注册表经 ``services.ontology_registry``。
"""

from datetime import datetime
from pathlib import Path

from fastapi import APIRouter

from services.ontology_versions import (
    activate_version, active_dir, ontology_root, serialized_ontology_io, stored_versions, version_number,
)
from errors import InvalidInputError, NotFoundError

from services import ontology_registry
from schemas import OntologyData
from services import (
    deployed_version_of,
    files_fingerprint,
    load_ontology_version,
    ontology_yaml_text,
    save_ontology_version,
    thread_store,
    version_exists,
    version_health,
)

router = APIRouter(prefix="/api/ontologies/{ontology_id}/deploy", tags=["本体部署"])


async def get_ontology_names(ontology_id: str) -> tuple[str, str]:
    """构建入口可以访问待构建工作区；普通明细接口只允许已生效本体。"""
    names = ontology_registry.scenario_and_ontology_of(ontology_id, include_pending=True)
    if not names:
        raise NotFoundError("本体不存在")
    return names

# 合并目标节：securities / data_engines 由 save_ontology_data 派生（全花名册
# 同步 / 独立文件），不从需求 yaml 里带进来（单一权威来源）
_MERGE_SECTIONS = (
    "concepts", "concept_relations", "object_relations", "functions", "behaviors", "rules",
)

# 关系节按「源概念 + 关系名 + 目标概念」去重（2026-12-12：关系名允许重复），其余节按 name
_RELATION_SECTIONS = ("concept_relations", "object_relations")


def merge_section_key(section: str, item):
    """合并去重键：关系用三元组，其余用 name；无键返回 None（不参与去重）。"""
    if section in _RELATION_SECTIONS:
        return (
            getattr(item, "source", None),
            getattr(item, "name", None),
            getattr(item, "target", None),
        )
    return getattr(item, "name", None)


def _collect_version_docs(ontology_name: str, scenario: str = "") -> dict[str, list[dict]]:
    """扫描全部需求线程，收集指定本体下已生成 yaml 的文档，按版本分组。

    版本号取自 thread .data.json 的 version 字段（对话创建时自动分配）。
    返回 {版本: [{md, yaml, thread_id, thread_title}]}；yaml 匹配规则与
    list_requirements 一致（同名优先 + source_file 回退）。
    """
    by_version: dict[str, list[dict]] = {}
    for tdir in thread_store.iter_thread_dirs():
        data = thread_store.read_thread_json(tdir)
        if data is None:
            continue
        if data.get("ontology_name") != ontology_name or (scenario and data.get("scenario_name") != scenario):
            continue

        version = (data.get("version") or "").strip()
        if not version:
            continue

        source_map = thread_store.yaml_source_map(tdir)
        for md in thread_store.list_md_files(tdir):
            req_name = md.name[:-3]
            matched = thread_store.match_ontology_yaml(tdir, req_name, md.name, source_map)
            if not matched:
                continue
            by_version.setdefault(version, []).append({
                "md": md.name,
                "yaml": matched,
                "thread_id": tdir.name,
                "thread_title": data.get("title", ""),
            })
    return by_version


def _merge_yaml_files(yaml_paths: list[Path], version: str) -> OntologyData:
    """按模板节顺序合并多个分片 yaml，一级目录去重（名字全局唯一），跳过重复的不再追加。

    metadata 采用继承式：source_file / source_thread / created_at 聚合自各分片的
    真实值（保留分片粒度），而非合成占位符。若某分片缺 metadata，则记录该分片
    yaml 文件名并标注「(无溯源)」，不虚构 md 文件名。
    """
    merged = OntologyData()
    seen: dict[str, set] = {s: set() for s in _MERGE_SECTIONS}
    skipped: dict[str, int] = {s: 0 for s in _MERGE_SECTIONS}
    source_files: list[str] = []
    source_threads: list[str] = []
    created_ats: list[str] = []

    for path in yaml_paths:
        raw = thread_store.read_yaml_dict(path)
        if not raw:
            continue
        doc = OntologyData(**raw)
        meta = doc.metadata if isinstance(doc.metadata, dict) else {}
        # 缺 source_file 时如实记录分片 yaml 名并标注，不虚构 md 文件名
        source_files.append(str(meta.get("source_file") or f"{path.name}(无溯源)"))
        st = str(meta.get("source_thread") or "")
        if st and st not in source_threads:
            source_threads.append(st)
        ca = str(meta.get("created_at") or "")
        if ca:
            created_ats.append(ca)
        for section in _MERGE_SECTIONS:
            for item in getattr(doc, section, []):
                key = merge_section_key(section, item)
                if key is not None and key in seen[section]:
                    skipped[section] += 1
                    continue
                if key is not None:
                    seen[section].add(key)
                getattr(merged, section).append(item)

    # metadata：source_* 继承自分片；created_at 取最新分片时间；shard_hash 用于幂等性判断；
    # scenario/ontology 名称与 id 由 _finalize_metadata 补全（preview 与 deploy 共用）
    merged.metadata = {
        "source_file": ", ".join(source_files),
        "source_thread": ", ".join(source_threads) if source_threads else "部署合并",
        "created_at": max(created_ats) if created_ats else datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "deployed_version": version,
        "shard_hash": files_fingerprint(yaml_paths),
    }
    if any(skipped.values()):
        merged.metadata["merge_skipped"] = skipped
    return merged


def _finalize_metadata(merged: OntologyData, ontology_id: str, ontology_name: str, sc_name: str) -> None:
    """给合并结果补上身份四元组（preview 与 deploy 共用，保证展示与落盘一致）。

    shard_hash 已在 _merge_yaml_files 中计算，此处不再处理。
    身份写入统一经 ``repositories.metadata.stamp_identity``（与 save_ontology_data /
    refresh_identity_metadata 同一实现）；注册表查不到本体 id 时回退调用方传入的
    ontology_id（仅 preview 的极端场景）。
    """
    from repositories.metadata import stamp_identity
    if not isinstance(merged.metadata, dict):
        merged.metadata = {}
    stamp_identity(merged.metadata, scenario_name=sc_name, ontology_name=ontology_name,
                   ontology_id_fallback=ontology_id)


def _resolve_version_docs(ontology_name: str, version: str, scenario: str = "") -> tuple[list[dict], list[Path]]:
    """按版本取文档列表与 yaml 路径；一个都没有则 404。"""
    docs = _collect_version_docs(ontology_name, scenario).get(version, [])
    if not docs:
        raise NotFoundError(f"版本「{version}」下没有已生成的本体文件")
    paths = [thread_store.thread_dir(d["thread_id"]) / d["yaml"] for d in docs]
    return docs, paths


@router.get("/versions")
async def list_deploy_versions(ontology_id: str):
    """列出该本体所有「至少有一个已生成 yaml」的版本、文档明细与存档健康状况。

    ``health.stale=True`` 表示该版本的存档由不同批次拼接而成（内容与 metadata
    可能互相矛盾），前端据此提示重新执行「本体合并」。
    """
    sc_name, ontology_name = await get_ontology_names(ontology_id)
    by_version = _collect_version_docs(ontology_name, sc_name)
    for name in stored_versions(sc_name, ontology_name):
        by_version.setdefault(name, [])
    versions = [
        {
            "version": v,
            "docs": docs,
            "count": len(docs),
            "health": version_health(sc_name, ontology_name, v),
        }
        for v, docs in sorted(by_version.items(), key=lambda pair: version_number(pair[0]), reverse=True)
    ]
    return {"versions": versions}


@router.get("/preview")
async def preview_deploy(ontology_id: str, version: str):
    """拼接该版本的所有 yaml，返回去重合并后的完整本体（不落盘）。"""
    sc_name, ontology_name = await get_ontology_names(ontology_id)
    docs, paths = _resolve_version_docs(ontology_name, version, sc_name)
    merged = _merge_yaml_files(paths, version)
    _finalize_metadata(merged, ontology_id, ontology_name, sc_name)
    return {
        "version": version,
        "docs": docs,
        "merged": merged.model_dump(exclude_none=True),
        "stats": {s: len(getattr(merged, s)) for s in _MERGE_SECTIONS},
    }


@router.get("/deployed")
async def get_deployed_ontology(ontology_id: str):
    """获取当前已部署的 ontology.yaml 原文（用于「已部署版本」查看）。"""
    sc_name, ontology_name = await get_ontology_names(ontology_id)
    content = ontology_yaml_text(sc_name, ontology_name)
    if content is None:
        raise NotFoundError("当前本体尚未部署")
    return {"content": content}


def _get_deployed_version(scenario_name: str, ontology_name: str) -> str:
    """当前部署的 ontology.yaml 中的 deployed_version（不存在则空串）。"""
    return deployed_version_of(scenario_name, ontology_name)


@router.get("/version-exists")
async def check_version_exists(ontology_id: str, version: str):
    """检查指定版本是否已存档到 versions/{version}/。"""
    sc_name, ontology_name = await get_ontology_names(ontology_id)
    exists = version_exists(sc_name, ontology_name, version)
    return {"exists": exists}


@router.get("/version-preview")
async def preview_version(ontology_id: str, version: str):
    """从 versions/{version}/ 读取已存档的三个 yaml 文件，返回合并内容。"""
    sc_name, ontology_name = await get_ontology_names(ontology_id)
    if not version_exists(sc_name, ontology_name, version):
        raise NotFoundError(f"版本「{version}」尚未存档，请先执行本体合并")

    merged = load_ontology_version(sc_name, ontology_name, version)
    stats = {s: len(getattr(merged, s)) for s in _MERGE_SECTIONS}
    return {
        "version": version,
        "docs": [],
        "merged": merged.model_dump(exclude_none=True),
        "stats": stats,
        "from_version_dir": True,
    }


@router.post("/save-version")
async def save_version(ontology_id: str, body: dict):
    """将 thread 分片合并后输出到 versions/{version}/ 三个 yaml 文件（「本体合并」按钮）。"""
    sc_name, ontology_name = await get_ontology_names(ontology_id)
    version = (body.get("version") or "").strip()
    if not version:
        raise InvalidInputError("请提供版本号")

    # 从 thread 合并
    _, paths = _resolve_version_docs(ontology_name, version, sc_name)
    merged = _merge_yaml_files(paths, version)
    _finalize_metadata(merged, ontology_id, ontology_name, sc_name)

    activated = _save_merged(sc_name, ontology_name, version, merged)

    stats = {s: len(getattr(merged, s)) for s in _MERGE_SECTIONS}
    return {
        "message": f"已将版本「{version}」合并结果保存到 versions/{version}/" + ("，首个版本已自动激活" if activated else ""),
        "activated": activated,
        "version": version,
        "stats": stats,
    }


@serialized_ontology_io
def _save_merged(sc_name: str, ontology_name: str, version: str, merged: OntologyData) -> bool:
    # 与手动部署共用同一把锁及发布校验，后续合并不得切换当前版本。
    first = active_dir(ontology_root(sc_name, ontology_name)) is None
    if first and not any(getattr(merged, key) for key in _MERGE_SECTIONS):
        raise InvalidInputError("首个版本不能是空本体，请先生成有效的本体分片")
    save_ontology_version(sc_name, ontology_name, version, merged)
    if first:
        _publish(sc_name, ontology_name, version)
    return first


@router.get("/deployed-version")
async def get_deployed_version_info(ontology_id: str):
    """获取当前部署的版本号。"""
    sc_name, ontology_name = await get_ontology_names(ontology_id)
    return {"deployed_version": _get_deployed_version(sc_name, ontology_name)}


@router.post("/deploy")
async def deploy_ontology(ontology_id: str, body: dict):
    """切换到已校验的版本，不复制文件。"""
    sc_name, ontology_name = await get_ontology_names(ontology_id)
    version = (body.get("version") or "").strip()
    if not version:
        raise InvalidInputError("请提供要部署的版本号")

    return _publish(sc_name, ontology_name, version)


@serialized_ontology_io
def _publish(sc_name: str, ontology_name: str, version: str):
    """锁内完成健康复核、备份与发布，避免校验后存档被另一次合并替换。"""
    health = version_health(sc_name, ontology_name, version)
    if not health["exists"]:
        raise InvalidInputError(f"版本「{version}」尚未存档，请先执行本体合并")

    if health["stale"]:
        raise InvalidInputError(f"存档不一致，请重新执行本体合并：{health['reason']}")

    # 发布前解析统计，避免提交后因存档无法解析而返回失败。
    merged = load_ontology_version(sc_name, ontology_name, version)
    # 获取当前部署版本
    current_deployed_version = _get_deployed_version(sc_name, ontology_name)

    if (merged.metadata.get("scenario_name"), merged.metadata.get("ontology_name")) != (sc_name, ontology_name):
        raise InvalidInputError("版本归属与当前本体不一致")
    activate_version(sc_name, ontology_name, version)

    stats = {s: len(getattr(merged, s)) for s in _MERGE_SECTIONS} if merged else {}

    return {
        "message": f"已部署版本「{version}」到 {sc_name}/{ontology_name}/",
        "deployed_version": version,
        "already_deployed": version == current_deployed_version,
        "stats": stats,
    }
