"""Service for reading/writing ontology YAML files.

分层（章程 II）：本模块为业务层；文件读写一律经数据访问层 ``repositories.fs_store``，
不直接 open / Path.write_text / shutil。
"""

import hashlib
import uuid
import re
from datetime import datetime
from pathlib import Path
from typing import Optional

from config import ONTO_MARKET_DIR
from services.ontology_publication import STATE, publish_files as _publish_files
from services.ontology_versions import serialized_ontology_io, active_dir, ontology_root
from errors import ConflictError, InternalError
from repositories import fs_store
from schemas import DataEngineItem, OntologyData, SecurityItem

# 顶层节名：`key:` 且顶格（无缩进），排除注释行
_TOP_KEY_RE = re.compile(r"^[A-Za-z_][\w-]*:", re.MULTILINE)


def split_yaml_top_sections(text: str) -> list[tuple[str, str]]:
    """按顶层 `key:` 切分 YAML 文本，返回 [(节名, 该节完整原文)]。

    首个顶层 key 之前的内容（文件头注释等）忽略。用文本切分而非 yaml.load+dump，
    以保留模板原始排版与注释。
    """
    lines = text.split("\n")
    bounds = [i for i, line in enumerate(lines)
              if line and not line[0].isspace() and _TOP_KEY_RE.match(line)]
    sections: list[tuple[str, str]] = []
    for n, start in enumerate(bounds):
        end = bounds[n + 1] if n + 1 < len(bounds) else len(lines)
        seg = "\n".join(lines[start:end]).rstrip("\n")
        sections.append((seg.split(":", 1)[0].strip(), seg))
    return sections


def slice_yaml_sections(text: str, keep: list[str]) -> str:
    """只保留 keep 中的顶层节（按模板原有顺序）；keep 为空或无一命中时回退原文。

    用于「本体生成」时按用户勾选的一级目录裁剪提示词模板，避免模型看到无关节
    后被诱导输出与本次需求文档无关的内容。
    """
    sections = split_yaml_top_sections(text)
    if not sections:
        return text
    kept = [seg for key, seg in sections if key in keep]
    return "\n".join(kept) if kept else text


def get_ontology_dir(scenario_name: str, ontology_name: str) -> Path:
    """Get the directory path for an ontology's YAML files."""
    directory = active_dir(ontology_root(scenario_name, ontology_name))
    if directory is None:
        raise ConflictError("本体尚未构建，请先合并首个版本")
    return directory


def _get_data_engines_path(scenario_name: str, ontology_name: str) -> Path:
    """数据引擎独立文件路径（与 ontology.yaml 同目录）。

    数据引擎是物理集成绑定（目标 MCP 工具+映射），与本体语义模型
    职责不同、变更频率不同，单独存放；ontology.yaml 中的 data_engines 段仅作
    迁移前的读时兼容回退，保存后固定清空（单一权威来源，防双写漂移）。
    """
    return get_ontology_dir(scenario_name, ontology_name) / "data_engines.yaml"


def _get_securities_path(scenario_name: str, ontology_name: str) -> Path:
    """行为安全管控独立文件路径（与 ontology.yaml 同目录）。

    安全管控（权限范围/人工确认）是运行面治理配置，与本体语义模型职责不同、
    变更频率不同，单独存放；文件为全花名册（每行为一条六字段记录），保存时
    自动同步行为增删并刷新 title/op_type 快照；ontology.yaml 中的
    securities 段仅作迁移前的读时兼容回退，保存后固定清空（单一权威来源）。
    """
    return get_ontology_dir(scenario_name, ontology_name) / "securities.yaml"


def get_yaml_path(scenario_name: str, ontology_name: str) -> Path:
    """Get the path to the ontology YAML file."""
    return get_ontology_dir(scenario_name, ontology_name) / "ontology.yaml"


def get_functions_dir(scenario_name: str, ontology_name: str) -> Path:
    """Get the directory for function code files."""
    return get_ontology_dir(scenario_name, ontology_name) / "functions"


def ensure_functions_dir(scenario_name: str, ontology_name: str) -> Path:
    """Ensure the functions directory exists and return its path."""
    return fs_store.ensure_dir(get_functions_dir(scenario_name, ontology_name))


def ensure_ontology_dir(scenario_name: str, ontology_name: str) -> Path:
    """Ensure the ontology directory exists and return its path."""
    return fs_store.ensure_dir(get_ontology_dir(scenario_name, ontology_name))


def _read_engines_file(path: Path) -> list[DataEngineItem]:
    """读数据引擎独立文件（**调用方保证文件存在**）；兼容「顶层 data_engines: 列表」与「整个文件即列表」。

    解析失败抛错给调用方——宁可报错也不静默回退到旧段（见契约 §2 有意分歧）。
    """
    raw = fs_store.read_yaml_strict(path) or {}
    items = raw.get("data_engines", []) if isinstance(raw, dict) else raw
    return [DataEngineItem(**e) for e in (items or [])]


def _read_securities_file(path: Path) -> list[SecurityItem]:
    """读安全管控独立文件（**调用方保证文件存在**）；形态兼容同 ``_read_engines_file``。"""
    raw = fs_store.read_yaml_strict(path) or {}
    items = raw.get("securities", []) if isinstance(raw, dict) else raw
    return [SecurityItem(**e) for e in (items or [])]


def _overlay_split_files(base_dir: Path, data: OntologyData) -> OntologyData:
    """把独立文件 data_engines.yaml / securities.yaml 覆盖进 data（存在才覆盖，缺失回退 ontology.yaml 旧段）。

    供「当前部署目录」与「版本存档目录」两处复用（B2 去重）。
    """
    engines_path = base_dir / "data_engines.yaml"
    securities_path = base_dir / "securities.yaml"
    if fs_store.exists(engines_path):
        data.data_engines = _read_engines_file(engines_path)
    if fs_store.exists(securities_path):
        data.securities = _read_securities_file(securities_path)
    return data


def _load_from_dir(base_dir: Path) -> OntologyData:
    """从目录读 ontology.yaml（缺失→空数据），再覆盖独立文件 data_engines/securities。"""
    onto_path = base_dir / "ontology.yaml"
    data = OntologyData()
    if fs_store.exists(onto_path):
        raw = fs_store.read_yaml_strict(onto_path) or {}
        data = OntologyData(**raw)
    if base_dir.parent.name == "versions":
        data.metadata = {**(data.metadata or {}), "deployed_version": base_dir.name}
    return _overlay_split_files(base_dir, data)


# 与前端 behavior-op-type.resolveOpType / agent ontology-gateway isWrite 同一推导规则
def _resolve_op_type(behavior) -> str:
    """推导行为操作类型：op_type 显式值为准；空 → query。

    实现已提为公开函数 ``services.op_type.resolve_op_type``（技能渲染层需要同一口径，
    章程 II 禁止跨模块引用私有符号）；此处保留私有外壳，既有调用点与行为不变。
    """
    from services.op_type import resolve_op_type
    return resolve_op_type(behavior)


def _sync_securities_roster(data: OntologyData) -> list[SecurityItem]:
    """全花名册同步：每个行为恒定一条记录。

    已有条目保留 scope/confirm/confirm_content 配置，title/op_type 快照强制刷新；
    新行为补默认条目（scope=everyone，confirm=command?True:False）；已删行为的条目移除。
    """
    existing = {s.action_name: s for s in data.securities}
    roster = []
    for b in data.behaviors:
        op = _resolve_op_type(b)
        sec = existing.get(b.name)
        if sec is None:
            sec = SecurityItem(action_name=b.name, scope=["everyone"], confirm=(op == "command"), confirm_content="")
        # 中文名快照只取行为 title：空就是空，绝不把英文 name 写进"中文名"字段
        sec.title = b.title
        sec.op_type = op
        roster.append(sec)
    return roster


def _sync_engine_titles(data: OntologyData) -> None:
    """数据引擎 title = 所属行为的中文名（写盘前强制刷新快照，2026-10-31）。

    与 ``_sync_securities_roster`` 同款：title 是**派生的中文名快照**，唯一权威源是
    ``BehaviorItem.title``，引擎侧不保留可独立编辑的值——否则行为改名/改中文名后
    引擎标题会陈旧，同一行为在页面上出现两个中文名。

    悬空引擎（``behavior_name`` 无对应行为）保留原值：不静默清空历史数据；
    正常路径由行为删除的级联清理兜底（见 routers/behaviors.delete_behavior）。
    """
    titles = {b.name: b.title for b in data.behaviors}
    for de in data.data_engines:
        if de.behavior_name in titles:
            de.title = titles[de.behavior_name]


def _load_ontology_data_uncached(scenario_name: str, ontology_name: str) -> OntologyData:
    """读盘 + 解析（load_ontology_data 的缓存未命中路径）。"""
    return _load_from_dir(get_ontology_dir(scenario_name, ontology_name))


def _mtime_ns(path: Path) -> int:
    """文件 mtime（纳秒）；文件不存在返回 -1，使"后来创建"必然触发缓存失效。"""
    try:
        return path.stat().st_mtime_ns
    except OSError:
        return -1


# 按 (scenario, ontology) 缓存解析结果，ontology.yaml + data_engines.yaml + securities.yaml 三 mtime 失效。
# 与 agent-backend OntologyGateway 的缓存语义一致；本进程保存时主动失效（见 save/write_yaml_raw），
# mtime 同时兜底进程外编辑（手动改文件、git pull）。
_ontology_cache: dict[tuple[str, str], tuple[int, int, int, int, OntologyData]] = {}


@serialized_ontology_io
def load_ontology_data(scenario_name: str, ontology_name: str) -> OntologyData:
    """Load ontology data from YAML file. Returns empty data if file doesn't exist.

    mtime 缓存命中时返回深拷贝——调用方会直接 mutate 返回对象（CRUD append/赋值），
    必须隔离缓存原件，否则未保存的修改会污染缓存。
    """
    key = (scenario_name, ontology_name)
    yaml_mtime = _mtime_ns(get_yaml_path(scenario_name, ontology_name))
    engines_mtime = _mtime_ns(_get_data_engines_path(scenario_name, ontology_name))
    securities_mtime = _mtime_ns(_get_securities_path(scenario_name, ontology_name))
    directory = get_ontology_dir(scenario_name, ontology_name)
    publication_mtime = (directory, _mtime_ns(directory / STATE))
    fingerprint = (yaml_mtime, engines_mtime, securities_mtime, publication_mtime)
    hit = _ontology_cache.get(key)
    if hit and hit[:4] == fingerprint:
        return hit[4].model_copy(deep=True)
    data = _load_ontology_data_uncached(scenario_name, ontology_name)
    _ontology_cache[key] = (*fingerprint, data)
    return data.model_copy(deep=True)


def _invalidate_ontology_cache(scenario_name: str, ontology_name: str) -> None:
    """本进程写盘后主动失效缓存（不依赖 mtime 粒度，保证写后读一致）。"""
    _ontology_cache.pop((scenario_name, ontology_name), None)


def _stamp_identity_metadata(data: OntologyData, scenario_name: str, ontology_name: str) -> None:
    """把身份四元组固化进 `data.metadata`（save 与 save_version 共用）。

    身份写入统一经 ``repositories.metadata.stamp_identity``（唯一实现），与其他写入方同口径。
    """
    from repositories.metadata import stamp_identity
    if not isinstance(data.metadata, dict):
        data.metadata = {}
    stamp_identity(data.metadata, scenario_name=scenario_name, ontology_name=ontology_name)


def _compact_concept_relations(ontology_dict: dict) -> None:
    """概念关系条目去掉空串字段（SubClassOf 锚点只保留两端属性，避免与派生值重复落盘）。

    SubClassOf 的 ``title`` / ``description`` 由概念设计**读时派生**（见
    ``services.concept_relations.derived_sub_class_rows``），落盘值永不回读，
    故无论空非空一律不写——否则就是"写而不读"的死数据。
    """
    rows = ontology_dict.get("concept_relations")
    if not rows:
        return
    for row in rows:
        if not isinstance(row, dict):
            continue
        if row.get("relation_type") == "SubClassOf":
            row.pop("title", None)
            row.pop("description", None)
        for key in [k for k, v in row.items() if v == ""]:
            row.pop(key)


def _prepare_split_output(data: OntologyData, scenario_name: str, ontology_name: str) -> tuple[dict, list, list]:
    """保存前统一预处理：stamp 身份 + 同步引擎标题/安全花名册 + 剥离两个独立文件段。

    返回 ``(ontology_dict, engines, securities)``。``save_ontology_data`` 与
    ``save_ontology_version`` 共用，保证「编辑保存」与「版本存档」的写盘产物口径一致。
    """
    _stamp_identity_metadata(data, scenario_name, ontology_name)
    # 数据引擎/安全管控拆写到独立文件；ontology.yaml 彻底不含这两个键（唯一权威来源 = 独立文件）。
    # 安全管控先做全花名册同步（补新行为默认条目、刷新 title/op_type 快照、移除已删行为），
    # 并回写 data.securities 让调用方在同一请求内读到同步后的结果。
    # 用 model_copy 避免改动调用方对象的其他部分（路由在 save 后仍可能读取 data.data_engines）。
    engines = data.data_engines
    _sync_engine_titles(data)
    data.securities = _sync_securities_roster(data)
    ontology_data = data.model_copy(update={"data_engines": [], "securities": []})
    ontology_dict = ontology_data.model_dump(exclude_none=True)
    ontology_dict.pop("data_engines", None)
    ontology_dict.pop("securities", None)
    _compact_concept_relations(ontology_dict)
    return ontology_dict, engines, data.securities


def _write_split_files(directory: Path, ontology_dict: dict, engines: list, securities: list) -> None:
    """把 ontology.yaml + 独立 data_engines.yaml / securities.yaml 写进指定目录（B1 去重）。"""
    fs_store.write_yaml(directory / "ontology.yaml", ontology_dict)
    fs_store.write_yaml(
        directory / "data_engines.yaml",
        {"data_engines": [e.model_dump(exclude_none=True) for e in engines]},
    )
    fs_store.write_yaml(
        directory / "securities.yaml",
        {"securities": [s.model_dump(exclude_none=True) for s in securities]},
    )


@serialized_ontology_io(create=True)
def save_ontology_data(scenario_name: str, ontology_name: str, data: OntologyData) -> None:
    """Save ontology data to YAML file."""
    directory = ensure_ontology_dir(scenario_name, ontology_name)
    if directory.parent.name == "versions":
        data.metadata = {**(data.metadata or {}), "deployed_version": directory.name}
        fs_store.ensure_dir(directory / "functions")
        fs_store.ensure_dir(directory / "skills")
    _save_bundle(directory, scenario_name, ontology_name, data)
    _invalidate_ontology_cache(scenario_name, ontology_name)


@serialized_ontology_io
def read_yaml_raw(scenario_name: str, ontology_name: str) -> Optional[str]:
    """Read YAML file content as raw string."""
    return fs_store.read_text_if_exists(get_yaml_path(scenario_name, ontology_name))


@serialized_ontology_io(create=True)
def write_yaml_raw(scenario_name: str, ontology_name: str, content: str) -> None:
    """Write raw YAML string to file, then parse and return the structured data."""
    ensure_ontology_dir(scenario_name, ontology_name)
    fs_store.write_text(get_yaml_path(scenario_name, ontology_name), content)
    _invalidate_ontology_cache(scenario_name, ontology_name)


# ─── Ontology Versions（版本存档 / 部署落地 / 部署前备份） ────────────────────────
# 三种写盘语义各自独立，实现见 services.ontology_versions（部署绝不改写版本存档）。
# 本模块只保留需要「本体数据组装」的两步（写入存档、读取存档），对外符号在此转发。
from services.ontology_versions import (  # noqa: E402  （包内转发，避开初始化顺序）
    version_dir as _get_version_dir,
    version_exists,
    version_health,
)


@serialized_ontology_io(create=True)
def save_ontology_version(scenario_name: str, ontology_name: str, version: str, data: OntologyData) -> None:
    """将合并后的本体数据保存到 versions/{version}/ 三个 yaml 文件。

    逻辑与 save_ontology_data 一致：数据引擎/安全管控拆写独立文件（共用 _prepare_split_output）。

    先在版本目录下的临时目录组装、再逐个原子替换：中途失败不会留下「三个文件只写了一部分」
    的版本目录（``version_exists`` 要求三文件齐全，半成品会被判成不存在，进而被反复覆盖）。
    """
    vdir = fs_store.ensure_dir(_get_version_dir(scenario_name, ontology_name, version))
    fs_store.ensure_dir(vdir / "functions")
    fs_store.ensure_dir(vdir / "skills")
    data.metadata = {**(data.metadata or {}), "deployed_version": version}
    _save_bundle(vdir, scenario_name, ontology_name, data)


def _save_bundle(directory: Path, scenario_name: str, ontology_name: str, data: OntologyData) -> None:
    """编辑保存与版本存档使用相同的快照和失败恢复逻辑。"""
    staging = fs_store.ensure_dir(directory / f".staging-{uuid.uuid4().hex}")
    try:
        ontology_dict, engines, securities = _prepare_split_output(data, scenario_name, ontology_name)
        _write_split_files(staging, ontology_dict, engines, securities)
        _publish_files(staging, directory)
    finally:
        fs_store.delete_tree(staging)


@serialized_ontology_io
def load_ontology_version(scenario_name: str, ontology_name: str, version: str) -> OntologyData:
    """从 versions/{version}/ 读取三个 yaml 文件，合并为 OntologyData。

    如果版本目录不存在，抛出 FileNotFoundError（读取逻辑与部署目录共用 _load_from_dir）。
    """
    vdir = _get_version_dir(scenario_name, ontology_name, version)
    if not fs_store.exists(vdir):
        raise FileNotFoundError(f"本体版本目录不存在: {vdir}")
    return _load_from_dir(vdir)





def list_ontology_yaml_files(scenario_name: str, ontology_name: str) -> list[dict]:
    """List all YAML files in the ontology directory."""
    dir_path = get_ontology_dir(scenario_name, ontology_name)
    files = []
    for f in sorted(fs_store.list_dir(dir_path)):
        if f.is_file() and f.suffix in (".yaml", ".yml"):
            files.append({"name": f.name, "path": str(f.relative_to(ONTO_MARKET_DIR))})
    return files


# 函数执行器（build_restricted_globals / run 入口）已迁至 mcp-shared/function_runner.py，
# 由 ontology-mcp 本地执行；core 仅保留保存期静态校验 _validate_function_code（routers/functions.py）。


# ─── 接口层可用的本体文件原语（本模块 = 本体领域存储出口；router MUST NOT 直连 repositories）───


@serialized_ontology_io
def ontology_yaml_text(scenario_name: str, ontology_name: str) -> Optional[str]:
    """部署 ontology.yaml 的原始文本；文件不存在返回 None。"""
    return fs_store.read_text_if_exists(get_yaml_path(scenario_name, ontology_name))


@serialized_ontology_io
def read_ontology_yaml_dict(scenario_name: str, ontology_name: str) -> dict:
    """部署 ontology.yaml 解析为 dict（不存在 / 非映射 → 空 dict）。"""
    path = get_yaml_path(scenario_name, ontology_name)
    if not fs_store.exists(path):
        return {}
    raw = fs_store.read_yaml(path)
    return raw if isinstance(raw, dict) else {}


@serialized_ontology_io(create=True)
def write_ontology_yaml_dict(scenario_name: str, ontology_name: str, raw: dict) -> None:
    """写回部署 ontology.yaml（仅用于 metadata 级改动，如 deployed_version）。

    与 ``write_yaml_raw`` 同口径：写后显式失效进程内缓存（不依赖 mtime 粒度）。
    """
    fs_store.write_yaml(get_yaml_path(scenario_name, ontology_name), raw)
    _invalidate_ontology_cache(scenario_name, ontology_name)


@serialized_ontology_io
def deployed_version_of(scenario_name: str, ontology_name: str) -> str:
    """当前部署版本（``ontology.yaml.metadata.deployed_version``）；无则空串。

    读取经 ``repositories.metadata.deployed_version_of``（走 metadata 段缓存，与清单同源），
    不再全量解析 ontology.yaml（契约 §1 唯一读取出口 + §4 缓存语义）。
    """
    from repositories.metadata import deployed_version_of as _metadata_deployed_version
    return _metadata_deployed_version(scenario_name, ontology_name)


def ontology_yaml_updated_at(scenario_name: str, ontology_name: str) -> str:
    """部署 ontology.yaml 的最后修改时间（``%Y-%m-%d %H:%M:%S``）；文件缺失 → 500。"""
    path = get_yaml_path(scenario_name, ontology_name)
    if not fs_store.exists(path):
        raise InternalError("本体文件不存在")
    return datetime.fromtimestamp(path.stat().st_mtime).strftime("%Y-%m-%d %H:%M:%S")


def files_fingerprint(paths) -> str:
    """多文件内容指纹（sha256 前 16 位）——分片合并的幂等判据。"""
    return hashlib.sha256(b"".join(fs_store.read_bytes(p) for p in paths)).hexdigest()[:16]


def parse_yaml_text(text: str):
    """解析 YAML 文本（YAML 格式口径唯一实现 = repositories.fs_store）。"""
    return fs_store.parse_yaml(text)
