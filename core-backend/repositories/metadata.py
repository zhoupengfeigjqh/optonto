"""场景 / 本体元数据存储（meta.json）—— 数据访问层。

原位于仓库根 ``metadata.py``（历史位置），2026-09-28 归位至数据访问层：
只有本层可直接做文件 I/O（章程 II：接口层–业务层–数据访问层），
业务层与接口层经本模块读写。

替代早期 SQLite + SQLAlchemy 方案，数据以 ``onto_market/{场景}/{本体}/meta.json`` 存放。
id 由扫描现有 meta.json 取最大值 +1 生成（无中心计数器，不引入额外状态）。

待构建工作区（active_version 显式为 null）用注册信息标识，不能当作线上本体。
已构建本体的 meta.json 负责**注册**（id 分配、创建登记、存在性判据）
与**非身份字段**（description / creator / created_at / updated_at）。本体身份四元组
（scenario_name / scenario_id / ontology_name / ontology_id）与本体名的**唯一读取来源**是
``<本体>/ontology.yaml`` 的 ``metadata``（见 ``read_ontology_identity``）；写入侧由
``create_ontology`` + ``save_ontology_data`` + ``refresh_identity_metadata`` 保证其恒新。
"""

import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from config import ONTO_MARKET_DIR
from version_paths import DEPLOY_FILES, THREADS_DIR_NAME, active_dir

from . import fs_store

logger = logging.getLogger(__name__)


# ─── Path helpers ──────────────────────────────────────────────────────────────

def _scenario_meta_path(scenario_name: str) -> Path:
    return ONTO_MARKET_DIR / scenario_name / "meta.json"


def _ontology_meta_path(scenario_name: str, ontology_name: str) -> Path:
    return ONTO_MARKET_DIR / scenario_name / ontology_name / "meta.json"


def _iter_dirs(path: Path) -> list[Path]:
    """列出子目录（跳过普通文件）；目录不存在返回空列表。"""
    return [d for d in fs_store.list_dir(path) if d.is_dir()]


# meta.json 读取缓存：path → ((mtime_ns, size), data)。
# 场景/本体清单是热路径（切场景、进设计页前置），而 .data 常挂在 Windows bind mount 上，
# 单次读盘约 20ms；按文件指纹缓存可避免每次清单请求重复读盘，写盘/外部编辑导致指纹变化后自动失效。
_META_JSON_CACHE: dict[Path, tuple[tuple[int, int], dict]] = {}


def _forget_meta_cache(path: Path) -> None:
    """写入/移动/删除后主动清理受影响路径的 meta.json 缓存，不依赖文件系统时间戳精度。"""
    target = Path(path)
    for key in list(_META_JSON_CACHE):
        if key == target or target in key.parents:
            _META_JSON_CACHE.pop(key, None)


def _read_meta(path: Path) -> Optional[dict]:
    """读取 meta.json；缺失、为空或损坏一律返回 None（调用方跳过该条目）。

    读出即**规范化 id 字段**（``id`` / ``scenario_id`` → 数字字符串 "1"）：
    本函数是所有 meta.json 读取的唯一出口，在这里收口可保证下游拿到的 id 只有一种类型，
    也兼容历史上写成整数的存量文件（无需先迁移也能正常工作）。
    """
    try:
        st = path.stat()
    except OSError:
        _META_JSON_CACHE.pop(path, None)
        return None
    fingerprint = (st.st_mtime_ns, st.st_size)
    hit = _META_JSON_CACHE.get(path)
    if hit and hit[0] == fingerprint:
        return dict(hit[1])                     # 浅拷贝：避免调用方就地修改污染缓存
    data = fs_store.read_json(path)
    if not isinstance(data, dict):
        _META_JSON_CACHE.pop(path, None)
        return None
    for key in ("id", "scenario_id"):
        if key in data:
            data[key] = normalize_id(data[key])
    _META_JSON_CACHE[path] = (fingerprint, data)
    return dict(data)


# ─── ID 口径 ───────────────────────────────────────────────────────────────────

# id 唯一口径：**数字字符串**（"1"，不是 1）。全部读写/比较/传参一律字符串，
# 只有"取下一个号"这一处（_next_*）临时转整数做 +1，随即转回字符串。
_ID_NUMERIC_KEYS = ("id", "scenario_id")
_IDENTITY_ID_KEYS = ("scenario_id", "ontology_id")


def normalize_id(value) -> Optional[str]:
    """把任意来源的 id 规范化为数字字符串；空值/非法值 → None。

    接受：``"1"`` / ``1`` / ``1.0`` / 前后带空白的字符串；拒绝：None / 空串 / 布尔 / 容器。
    刻意**不校验是否为纯数字**：id 形式由注册表分配，读取侧只做类型归一（避免读取比写入更严，
    否则一个手工改坏的文件会让整条链路 404 而不是给出可诊断的告警）。
    """
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return str(int(value)) if value.is_integer() else None
    if isinstance(value, str):
        text = value.strip()
        return text or None
    return None


def id_as_int(value) -> int:
    """id → 整数（**仅供「取下一个号」这类算术**；其余场景一律用字符串）。非法 → 0。"""
    normalized = normalize_id(value)
    try:
        return int(normalized) if normalized is not None else 0
    except (TypeError, ValueError):
        return 0


# ─── ID generation (scan-based) ────────────────────────────────────────────────

def _next_scenario_id() -> str:
    max_id = 0
    for d in _iter_dirs(ONTO_MARKET_DIR):
        meta = _read_meta(d / "meta.json")
        if meta:
            max_id = max(max_id, id_as_int(meta.get("id")))
    return str(max_id + 1)


def _next_ontology_id() -> str:
    max_id = 0
    for scenario_dir in _iter_dirs(ONTO_MARKET_DIR):
        for ontology_dir in _iter_dirs(scenario_dir):
            meta = _read_meta(ontology_dir / "meta.json")
            if meta:
                max_id = max(max_id, id_as_int(meta.get("id")))
    return str(max_id + 1)


# ─── Scenario CRUD ─────────────────────────────────────────────────────────────

def list_scenarios() -> list[dict]:
    scenarios = []
    for d in _iter_dirs(ONTO_MARKET_DIR):
        meta = _read_meta(d / "meta.json")
        if meta:
            scenarios.append(meta)
    # 统一按 updated_at 排序（此前先按目录 mtime 排序再按 updated_at 重排，第一次排序无效）
    scenarios.sort(key=lambda s: s.get("updated_at", ""), reverse=True)
    return scenarios


def get_scenario_by_id(scenario_id: str) -> Optional[dict]:
    scenario_id = normalize_id(scenario_id)           # 入参归一，避免 "1" / 1 混型
    if scenario_id is None:
        return None
    for s in list_scenarios():
        if s.get("id") == scenario_id:
            return s
    return None


def get_scenario_by_name(name: str) -> Optional[dict]:
    for s in list_scenarios():
        if s.get("name") == name:
            return s
    return None


def create_scenario(name: str, description: str = "") -> dict:
    now = datetime.now(timezone.utc).isoformat()
    scenario = {
        "id": _next_scenario_id(),
        "name": name,
        "description": description,
        "created_at": now,
        "updated_at": now,
    }
    fs_store.write_json(ONTO_MARKET_DIR / name / "meta.json", scenario)
    _forget_meta_cache(ONTO_MARKET_DIR / name / "meta.json")
    return scenario


def update_scenario(scenario_id: str, name: Optional[str] = None, description: Optional[str] = None) -> Optional[dict]:
    scenario = get_scenario_by_id(scenario_id)
    if not scenario:
        return None
    old_name = scenario["name"]
    if name is not None:
        scenario["name"] = name
    if description is not None:
        scenario["description"] = description
    scenario["updated_at"] = datetime.now(timezone.utc).isoformat()

    # If name changed, move directory
    if name is not None and name != old_name:
        fs_store.move_path(ONTO_MARKET_DIR / old_name, ONTO_MARKET_DIR / name)
        _forget_meta_cache(ONTO_MARKET_DIR / old_name)

    fs_store.write_json(_scenario_meta_path(scenario["name"]), scenario)
    _forget_meta_cache(ONTO_MARKET_DIR / scenario["name"])
    return scenario


def delete_scenario(scenario_id: str) -> bool:
    scenario = get_scenario_by_id(scenario_id)
    if not scenario:
        return False
    fs_store.delete_tree(ONTO_MARKET_DIR / scenario["name"])
    _forget_meta_cache(ONTO_MARKET_DIR / scenario["name"])
    return True


# ─── Ontology CRUD ─────────────────────────────────────────────────────────────

def list_ontologies_by_scenario(scenario_name: str) -> list[dict]:
    """仅扫描指定场景目录列本体清单（不遍历其他场景，避免切场景时读遍全库 meta/yaml）。"""
    scenario_dir = ONTO_MARKET_DIR / scenario_name
    if not scenario_dir.is_dir():
        return []
    results = []
    for ontology_dir in sorted(_iter_dirs(scenario_dir)):
        row = _build_ontology_row(ontology_dir, scenario_dir.name, include_pending=True)
        if row is not None:
            results.append(row)
    results.sort(key=lambda o: o.get("updated_at", ""), reverse=True)
    return results


def list_ontology_dir_names(scenario_name: str) -> list[str]:
    """按目录**物理枚举**场景下的本体目录名（不读身份）。

    供"改名回刷"使用：改名后 identity 尚未同步，若走 list_ontologies_by_scenario（读身份）
    会因"与目录不一致"被跳过而自锁（找不到要回刷的对象）。
    """
    return sorted(d.name for d in _iter_dirs(ONTO_MARKET_DIR / scenario_name))


def stamp_identity(metadata_dict: dict, *, scenario_name: str, ontology_name: str,
                   ontology_id_fallback: Optional[str] = None) -> None:
    """把本体身份四元组写进 ``metadata`` 映射——**唯一写入实现**。

    四个写入方共用（save / save-version / 改名回刷 / 部署合并），避免"同一身份、三种写法"漂移：

    - 名字取当前（目录）名；
    - id 取注册表（``registry_ids``，分配权威）；注册表查不到本体 id 时回退 ``ontology_id_fallback``
      （仅预览等极端场景由调用方显式传入，save 路径不传 = 不兜底）；
    - 恒清理已废弃的 ``name`` 键（本体名以 ``ontology_name`` 为准，读取侧已无任何消费方）。
    """
    scenario_id, ontology_id = registry_ids(scenario_name, ontology_name)
    if ontology_id is None:
        ontology_id = ontology_id_fallback
    metadata_dict.pop("name", None)
    metadata_dict["scenario_name"] = scenario_name
    metadata_dict["scenario_id"] = scenario_id
    metadata_dict["ontology_name"] = ontology_name
    metadata_dict["ontology_id"] = ontology_id


def refresh_identity_metadata(scenario_name: str, ontology_name: str) -> bool:
    """按当前目录名 + 注册表回刷 `<本体>/ontology.yaml` 的 metadata 身份四元组。

    何时需要：**改名（场景/本体）与部署**——两者都会让 yaml 里的身份落后于目录名，
    而身份的唯一读取来源就是 metadata（落后 → 读取侧判为不可信 → 清单/路由整条跳过）。

    只 patch metadata 段并原样写回（不重写语义模型，避免丢失模型中未声明的历史字段）。
    身份写入统一经 :func:`stamp_identity`（与其他写入方同口径）。
    返回 False = 未找到本体目录/ontology.yaml（调用方按需告警）。
    """
    ontology_dir = ONTO_MARKET_DIR / scenario_name / ontology_name
    meta = _read_meta(ontology_dir / "meta.json")
    current = active_dir(ontology_dir)
    if not meta or current is None or not (current / "ontology.yaml").exists():
        return False
    directories = [current] if current == ontology_dir else fs_store.list_dir(ontology_dir / "versions")
    for directory in directories:
        if (not directory.is_dir() or directory.is_symlink()
                or directory.name == THREADS_DIR_NAME):
            continue
        path = directory / "ontology.yaml"
        raw = fs_store.read_yaml(path)
        if isinstance(raw, dict):
            md = raw.get("metadata")
            if not isinstance(md, dict):
                md = {}
            stamp_identity(md, scenario_name=scenario_name, ontology_name=ontology_name)
            raw["metadata"] = md
            fs_store.write_yaml(path, raw)
    return True


# ─── 本体身份四元组：唯一读取来源 = ontology.yaml.metadata ────────────────────────
# 口径（2026-10-01 统一）：scenario_name / scenario_id / ontology_name / ontology_id（以及本体名 name）
# 一律只从 `<本体>/ontology.yaml` 的 metadata 读；**不再**用目录名或 meta.json 兜底推导。
# 写入侧保证其恒新：create_ontology（路由创建后立即 save_ontology_data）、save_ontology_data、
# 改名（update_scenario / update_ontology 路由）三处都会刷新。

_IDENTITY_KEYS = ("scenario_name", "scenario_id", "ontology_name", "ontology_id")


# ontology.yaml 的 metadata 段缓存：path → ((mtime_ns, size), metadata)。
# 只缓存 metadata 段（不缓存整个文件、不做身份兜底）：身份读取是**每个按本体操作的路由前置**
# 的热路径，而完整解析 30KB YAML 实测约 50ms（容器内 bind mount + 纯 Python 解析）——
# 不缓存时每次点页签都要重解析全量本体（4 个本体 ≈ 250ms），这是"切页签转圈"的主因。
# 失效靠文件 (mtime_ns, size)：进程内写盘与进程外手动改文件都会改动其一。
_YAML_META_CACHE: dict[Path, tuple[tuple[int, int], dict]] = {}


def _read_ontology_yaml_metadata(ontology_dir: Path) -> dict:
    """读 `<本体>/ontology.yaml` 的 metadata 段（缺失/损坏/非 dict → 空 dict）。

    返回**只读**对象（调用方只 get，不得 mutate）；缓存命中不含重新解析成本。
    """
    directory = active_dir(ontology_dir)
    if directory is None:
        return {}
    path = directory / "ontology.yaml"
    try:
        st = path.stat()
    except OSError:
        _YAML_META_CACHE.pop(path, None)
        return {}
    fingerprint = (st.st_mtime_ns, st.st_size)
    hit = _YAML_META_CACHE.get(path)
    if hit and hit[0] == fingerprint:
        return hit[1]
    raw = fs_store.read_yaml(path)
    md = raw.get("metadata") if isinstance(raw, dict) else None
    md = md if isinstance(md, dict) else {}
    if path.parent != ontology_dir:
        md = {**md, "deployed_version": path.parent.name}
    _YAML_META_CACHE[path] = (fingerprint, md)
    return md


def read_ontology_identity(ontology_dir: Path, *, scenario_dir_name: str,
                           ontology_dir_name: str) -> Optional[dict]:
    """本体身份四元组（唯一来源 = ontology.yaml.metadata）；不可信时返回 None（调用方跳过并告警）。

    不可信 = metadata 缺失 / 四元组任一项为空 / **与所在目录名不一致**（数据被外部篡改的信号）。
    刻意不做"退回目录名或 meta.json"的兜底：身份只认一个来源，兜底会让两种语义并存（这正是本次要消除的问题）。
    """
    md = _read_ontology_yaml_metadata(ontology_dir)
    ident = {k: md.get(k) for k in _IDENTITY_KEYS}
    for key in _IDENTITY_ID_KEYS:                     # id 一律数字字符串（兼容存量 int）
        ident[key] = normalize_id(ident[key])
    if any(v is None or v == "" for v in ident.values()):
        return None
    if ident["scenario_name"] != scenario_dir_name or ident["ontology_name"] != ontology_dir_name:
        return None
    return ident


def _pending_identity(directory: Path, meta: dict) -> Optional[dict]:
    """仅新建工作区可用注册身份，绝不为损坏或缺失的存量 YAML 兜底。"""
    if meta.get("active_version", "") is not None or meta.get("name") != directory.name:
        return None
    scenario = _read_meta(directory.parent / "meta.json")
    if not scenario or not meta.get("id") or not scenario.get("id") or scenario["id"] != meta.get("scenario_id"):
        return None
    return {"scenario_name": directory.parent.name, "scenario_id": scenario["id"],
            "ontology_name": directory.name, "ontology_id": meta["id"]}


def _build_ontology_row(ontology_dir: Path, scenario_dir_name: str, *, include_pending: bool) -> Optional[dict]:
    """把一个本体目录组装为清单行；身份不可信/未注册返回 None。"""
    meta = _read_meta(ontology_dir / "meta.json")
    if not meta:
        return None
    if meta.get("active_version", "") is None:
        if include_pending and (pending := _pending_identity(ontology_dir, meta)):
            return {**meta, **pending, "deployed_version": "", "has_version": False}
        return None
    ident = read_ontology_identity(
        ontology_dir, scenario_dir_name=scenario_dir_name,
        ontology_dir_name=ontology_dir.name)
    if ident is None:
        logger.warning(
            "本体 %s/%s 的 ontology.yaml.metadata 缺失或与目录名不一致，已跳过（身份以 metadata 为唯一来源）",
            scenario_dir_name, ontology_dir.name)
        return None
    md = _read_ontology_yaml_metadata(ontology_dir)
    row = dict(meta)                        # 非身份字段
    row.update(ident)                       # 身份四元组：以 metadata 覆盖
    row["id"] = ident["ontology_id"]        # id 键（对外唯一标识）同样只认 metadata
    row["name"] = ident["ontology_name"]    # 本体名同样只认 metadata
    row["deployed_version"] = str(md.get("deployed_version") or "")
    row["has_version"] = has_active_version(ontology_dir, meta)
    return row


def list_all_ontologies(*, include_pending: bool = False) -> list[dict]:
    """跨场景全量本体清单。

    身份四元组与本体名 `name` **统一取自 ontology.yaml.metadata**；meta.json 只贡献非身份字段
    （description / creator / created_at / updated_at）与"本体存在"的注册判据。metadata 不可信的本体
    跳过并告警——见 read_ontology_identity 的口径说明。
    """
    results = []
    for scenario_dir in sorted(_iter_dirs(ONTO_MARKET_DIR)):
        for ontology_dir in sorted(_iter_dirs(scenario_dir)):
            row = _build_ontology_row(ontology_dir, scenario_dir.name, include_pending=include_pending)
            if row is not None:
                results.append(row)
    results.sort(key=lambda o: o.get("updated_at", ""), reverse=True)
    return results


def has_active_version(directory: Path, meta: dict) -> bool:
    """旧布局只要求根目录本体；版本化布局要求生效指针和整套文件。"""
    if "active_version" not in meta:
        return (directory / "ontology.yaml").is_file()
    current = active_dir(directory)
    return current is not None and all((current / name).is_file() for name in DEPLOY_FILES)


def deployed_version_of(scenario_name: str, ontology_name: str) -> str:
    """当前部署版本（``ontology.yaml.metadata.deployed_version``）；无则空串。

    metadata 读取走 ``_read_ontology_yaml_metadata``（带缓存），与清单同源，
    避免「单本体 GET」这条热路径每次都全量解析 ontology.yaml（见契约 §4）。
    """
    md = _read_ontology_yaml_metadata(ONTO_MARKET_DIR / scenario_name / ontology_name)
    return str(md.get("deployed_version") or "")


def get_ontology_by_id(ontology_id: str) -> Optional[tuple[dict, str, str]]:
    """**物理定位**本体（供改名/删除等目录操作）：返回 (meta.json, 场景目录名, 本体目录名)。

    返回的名字是**目录名**（物理路径锚点），用于拼路径/移动目录，不是身份读取出口。
    匹配优先 yaml.metadata.ontology_id（身份唯一来源），再回退注册表 id —— 回退是刻意的：
    身份不可信（如 metadata 名字与目录不一致）时仍要能通过接口改名/删除来修复，否则只能手工改文件。
    """
    ontology_id = normalize_id(ontology_id)
    if ontology_id is None:
        return None
    for scenario_dir in _iter_dirs(ONTO_MARKET_DIR):
        for ontology_dir in _iter_dirs(scenario_dir):
            meta = _read_meta(ontology_dir / "meta.json")
            if not meta:
                continue
            md = _read_ontology_yaml_metadata(ontology_dir)
            if (normalize_id(md.get("ontology_id")) == ontology_id
                    or meta.get("id") == ontology_id):
                return meta, scenario_dir.name, ontology_dir.name
    return None


def registry_ids(scenario_name: str, ontology_name: str) -> tuple[Optional[str], Optional[str]]:
    """(scenario_id, ontology_id)：**id 的分配权在注册表**（meta.json，扫描现有 id 取 max+1）。

    yaml.metadata 里的 id 是它的读取镜像；写入侧（``save_ontology_data`` /
    ``refresh_identity_metadata`` / deploy 的 ``_finalize_metadata``）统一经本函数取值，
    避免"多处各自查 id"造成口径分裂。
    """
    scenario = get_scenario_by_name(scenario_name)
    meta = _read_meta(ONTO_MARKET_DIR / scenario_name / ontology_name / "meta.json")
    return (scenario.get("id") if scenario else None), (meta.get("id") if meta else None)


def create_ontology(scenario_name: str, name: str, description: str = "", creator: str = "") -> Optional[dict]:
    scenario = get_scenario_by_name(scenario_name)
    if not scenario:
        return None
    now = datetime.now(timezone.utc).isoformat()
    ontology = {
        "id": _next_ontology_id(),
        "active_version": None,
        "scenario_id": scenario["id"],
        "name": name,
        "description": description,
        "creator": creator,
        "created_at": now,
        "updated_at": now,
    }
    fs_store.write_json(ONTO_MARKET_DIR / scenario_name / name / "meta.json", ontology)
    _forget_meta_cache(ONTO_MARKET_DIR / scenario_name / name / "meta.json")
    return ontology


def update_ontology(ontology_id: str, name: Optional[str] = None, description: Optional[str] = None, creator: Optional[str] = None) -> Optional[dict]:
    result = get_ontology_by_id(ontology_id)
    if not result:
        return None
    ontology, scenario_name, old_onto_name = result
    if name is not None:
        ontology["name"] = name
    if description is not None:
        ontology["description"] = description
    if creator is not None:
        ontology["creator"] = creator
    ontology["updated_at"] = datetime.now(timezone.utc).isoformat()

    # If name changed, move directory
    if name is not None and name != old_onto_name:
        fs_store.move_path(
            ONTO_MARKET_DIR / scenario_name / old_onto_name,
            ONTO_MARKET_DIR / scenario_name / name,
        )
        _forget_meta_cache(ONTO_MARKET_DIR / scenario_name / old_onto_name)

    fs_store.write_json(_ontology_meta_path(scenario_name, ontology["name"]), ontology)
    _forget_meta_cache(ONTO_MARKET_DIR / scenario_name / ontology["name"])
    return ontology


def delete_ontology(ontology_id: str) -> bool:
    result = get_ontology_by_id(ontology_id)
    if not result:
        return False
    _, scenario_name, ontology_name = result
    fs_store.delete_tree(ONTO_MARKET_DIR / scenario_name / ontology_name)
    _forget_meta_cache(ONTO_MARKET_DIR / scenario_name / ontology_name)
    return True


def ontology_identity_by_name(scenario_name: str, ontology_name: str) -> Optional[dict]:
    """供构建线程取身份：待构建查注册信息，其余只认 YAML。"""
    ontology_dir = ONTO_MARKET_DIR / scenario_name / ontology_name
    if active_dir(ontology_dir) is None:
        return _pending_identity(ontology_dir, _read_meta(ontology_dir / "meta.json") or {})
    return read_ontology_identity(ontology_dir, scenario_dir_name=scenario_name,
                                  ontology_dir_name=ontology_name)


def get_ontology_name_by_id(ontology_id: str, *, include_pending: bool = False) -> Optional[tuple[str, str]]:
    """只有构建入口允许按注册身份访问尚未生成版本的工作区。"""
    ontology_id = normalize_id(ontology_id)           # 入参也归一：int/"1"/" 1 " 等价
    if ontology_id is None:
        return None
    for o in list_all_ontologies(include_pending=include_pending):
        if o.get("id") == ontology_id:
            return o["scenario_name"], o["ontology_name"]
    return None
