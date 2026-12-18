"""直读 .data + mtime 指纹热加载（运行面唯一数据源）。

与 core-backend 的唯一耦合是 .data 文件契约：meta.json（场景花名册与本体注册）、
ontology.yaml（语义模型 + **本体身份**）、data_engines.yaml / securities.yaml（独立文件，单一权威）。

**身份四元组唯一读取来源 = ontology.yaml 的 ``metadata``（2026-10-01 统一）**：
``scenario_name`` / ``scenario_id`` / ``ontology_name`` / ``ontology_id`` 以及本体名 ``name``
一律从 metadata 读，**不用目录名或 meta.json 兜底**（与 core ``repositories/metadata`` 同口径）。
写入侧保证其恒新：core 新建本体即落 metadata；改名（场景/本体）与部署后由
``repositories.metadata.refresh_identity_metadata`` 回刷；metadata 缺失或与目录名不一致 →
该本体跳过并告警（不静默兜底，避免两种语义并存）。

``deployed_version`` 同样读自 metadata：版本是"部署状态"，事实源在部署产物与
``versions/`` 存档，不写进 meta.json。``list_scenarios`` 仍读场景级 meta.json——
场景没有 ontology.yaml，且那不属于"本体身份"读取。

运行面只读不写；缓存按三文件 mtime 失效，与 core services.load_ontology_data 同语义。

返回全部是 plain dict（yaml.safe_load / json.load 原物），不依赖 core 的 pydantic schemas——
运行面只读取字段，不参与设计期校验。
"""

import json
import logging
import os
import sys
import threading
from pathlib import Path
from version_paths import active_dir

import yaml

from tool_contract import normalize_id

logger = logging.getLogger("mcp-shared.data_store")

DATA_DIR = Path(os.getenv("DATA_DIR", "/app/.data"))
ONTO_MARKET_DIR = DATA_DIR / "onto_market"
COMMON_DIR = DATA_DIR / "common_functions"
COMMON_MANIFEST_PATH = COMMON_DIR / "functions.json"


def _mtime_ns(path: Path) -> int:
    """文件 mtime（纳秒）；文件不存在返回 -1，使"后来创建"必然触发缓存失效。"""
    try:
        return path.stat().st_mtime_ns
    except OSError:
        return -1


def _read_json(path: Path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        return None


def _read_yaml(path: Path):
    with open(path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)


# ─── 场景花名册（场景级 meta.json；场景没有 ontology.yaml，不属"本体身份"读取）──────

def list_scenarios() -> list[dict]:
    scenarios = []
    if not ONTO_MARKET_DIR.exists():
        return scenarios
    for d in ONTO_MARKET_DIR.iterdir():
        if not d.is_dir():
            continue
        data = _read_json(d / "meta.json")
        if isinstance(data, dict):
            for key in ("id", "scenario_id"):        # id 一律数字字符串（兼容存量 int）
                if key in data:
                    data[key] = normalize_id(data[key])
            scenarios.append(data)
    scenarios.sort(key=lambda s: s.get("updated_at", ""), reverse=True)
    return scenarios


# ─── 本体身份四元组：唯一读取来源 = ontology.yaml.metadata（与 core repositories/metadata 同口径）──
_IDENTITY_KEYS = ("scenario_name", "scenario_id", "ontology_name", "ontology_id")


def _ontology_metadata(scenario_name: str, ontology_name: str) -> dict:
    """`<本体>/ontology.yaml` 的 metadata 段（经 load_ontology_data 的 mtime 缓存；缺失/损坏 → {}）。

    走缓存而非每次重新解析：本函数经 list_all_ontologies 进入 get_ontology_names，
    而后者在**每次函数/行为调用的路由前置**热路径上。
    """
    try:
        data = load_ontology_data(scenario_name, ontology_name)
    except Exception:      # 损坏的 yaml 不得影响清单与路由
        return {}
    md = data.get("metadata") if isinstance(data, dict) else None
    return md if isinstance(md, dict) else {}


def _identity_from_metadata(md: dict, scenario_dir_name: str,
                            ontology_dir_name: str) -> dict | None:
    """metadata 段 → 身份四元组；任一项为空或与所在目录名不一致 → None（调用方跳过并告警）。"""
    ident = {k: md.get(k) for k in _IDENTITY_KEYS}
    for key in ("scenario_id", "ontology_id"):      # id 一律数字字符串（兼容存量 int）
        ident[key] = normalize_id(ident[key])
    if any(v is None or v == "" for v in ident.values()):
        return None
    if ident["scenario_name"] != scenario_dir_name or ident["ontology_name"] != ontology_dir_name:
        return None
    return ident


def ontology_identity(scenario_name: str, ontology_name: str) -> dict | None:
    """本体身份四元组（唯一来源 = ontology.yaml.metadata）；不可信时 None。"""
    return _identity_from_metadata(_ontology_metadata(scenario_name, ontology_name),
                                    scenario_name, ontology_name)


def list_all_ontologies() -> list[dict]:
    """跨场景全量本体清单（身份与本体名取自 ontology.yaml.metadata）。

    meta.json 只贡献非身份字段（description / creator / created_at / updated_at）与
    "本体存在"的注册判据；身份缺失或与目录名不一致的本体**跳过并告警**（不兜底推导，
    见模块 docstring 的统一口径）。
    """
    results = []
    if not ONTO_MARKET_DIR.exists():
        return results
    for scenario_dir in sorted(ONTO_MARKET_DIR.iterdir()):
        if not scenario_dir.is_dir():
            continue
        for ontology_dir in sorted(scenario_dir.iterdir()):
            if not ontology_dir.is_dir():
                continue
            meta = _read_json(ontology_dir / "meta.json")
            if not isinstance(meta, dict) or meta.get("active_version", "") is None:
                continue
            md = _ontology_metadata(scenario_dir.name, ontology_dir.name)
            ident = _identity_from_metadata(md, scenario_dir.name, ontology_dir.name)
            if ident is None:
                print(f"[data_store] 本体 {scenario_dir.name}/{ontology_dir.name} 的 ontology.yaml.metadata "
                      f"缺失或与目录名不一致，已跳过（身份唯一来源 = metadata）", file=sys.stderr)
                continue
            row = dict(meta)                      # 非身份字段
            row.update(ident)                     # 身份四元组：metadata 覆盖
            row["id"] = ident["ontology_id"]      # id 键（工具/路由/get_ontology_names 用）同样只认 metadata
            row["name"] = ident["ontology_name"]  # 本体名同样只认 metadata
            row["deployed_version"] = str(md.get("deployed_version") or "")
            results.append(row)
    results.sort(key=lambda o: o.get("updated_at", ""), reverse=True)
    return results


def get_ontology_names(ontology_id: str) -> tuple[str, str] | None:
    """ontology_id（数字字符串）→ (scenario_name, ontology_name)；未找到返回 None。"""
    oid = normalize_id(ontology_id)                 # 入参归一，避免调用方传 int
    if oid is None:
        return None
    for o in list_all_ontologies():
        if o.get("id") == oid:
            return o["scenario_name"], o["ontology_name"]
    return None


# ─── 本体数据（ontology.yaml + data_engines.yaml + securities.yaml 三文件合并）────

def _ontology_dir(scenario_name: str, ontology_name: str) -> Path:
    directory = active_dir(ONTO_MARKET_DIR / scenario_name / ontology_name)
    if directory is None:
        raise KeyError("本体尚未构建")
    return directory


_FINGERPRINT_FILES = ("ontology.yaml", "meta.json", "data_engines.yaml", "securities.yaml", ".publication.json")
_FINGERPRINT_LOCK = threading.RLock()
# 指纹快速校验缓存：上次全量扫描的文件/目录指纹 + 结果。
# 每次行为调用都全量 glob+stat 代价高；未变化时只复核已登记路径，变化（含新增/删除本体）时回退全量扫描。
_FINGERPRINT_CACHE: dict = {"root": None, "fingerprint": None, "watched": (), "dirs": ()}


def _stat_signature(path: Path) -> tuple[int, int] | None:
    try:
        st = path.stat()
    except OSError:
        return None
    return (st.st_mtime_ns, st.st_size)


def _dir_mtime_ns(path: Path) -> int | None:
    try:
        return path.stat().st_mtime_ns
    except OSError:
        return None


def _scan_market_fingerprint(root: Path) -> tuple[tuple[int, int], list, list]:
    """全量扫描在线目录：返回 (指纹, 待复核文件签名, 待复核目录 mtime)。"""
    stamps = []
    watched: list[tuple[Path, tuple[int, int] | None]] = []
    root_mtime = _dir_mtime_ns(root)
    dirs: list[tuple[Path, int | None]] = [(root, root_mtime)]
    if root_mtime is None:
        return (0, hash(())), watched, dirs
    try:
        scenarios = [d for d in root.iterdir() if d.is_dir()]
    except OSError:
        return (0, hash(())), watched, dirs
    for scenario_dir in scenarios:
        dirs.append((scenario_dir, _dir_mtime_ns(scenario_dir)))
        try:
            bases = [b for b in scenario_dir.iterdir() if b.is_dir()]
        except OSError:
            continue
        for base in bases:
            current = active_dir(base)
            # meta.json 无论是否已部署都要复核：待发布本体部署后 active_version 变化靠它发现
            meta_path = base / "meta.json"
            meta_sig = _stat_signature(meta_path)
            watched.append((meta_path, meta_sig))
            if meta_sig is not None:
                stamps.append((str(meta_path), meta_sig[0], meta_sig[1]))
            if current is None:
                continue
            for name in _FINGERPRINT_FILES:
                if name == "meta.json":
                    continue
                path = current / name
                sig = _stat_signature(path)
                watched.append((path, sig))
                if sig is not None:
                    stamps.append((str(path), sig[0], sig[1]))
    return (len(stamps), hash(tuple(sorted(stamps)))), watched, dirs


def _market_unchanged(root: Path, cache: dict) -> bool:
    if cache["root"] != root or cache["fingerprint"] is None:
        return False
    for path, expected in cache["dirs"]:
        if _dir_mtime_ns(path) != expected:
            return False
    for path, expected in cache["watched"]:
        if _stat_signature(path) != expected:
            return False
    return True


def ontology_market_fingerprint() -> tuple[int, int]:
    """仅扫描在线目录。任一本体的引擎、权限或发布标记变化均应刷新行为索引。

    未变化走快速复核路径（只 stat 已登记文件与目录）；有变化时回退全量扫描，
    并刷新快速复核清单，保证新增/删除/改名/发布都能立即反映。
    """
    root = ONTO_MARKET_DIR
    with _FINGERPRINT_LOCK:
        cache = _FINGERPRINT_CACHE
        if _market_unchanged(root, cache):
            return cache["fingerprint"]
        fingerprint, watched, dirs = _scan_market_fingerprint(root)
        cache.update(root=root, fingerprint=fingerprint, watched=watched, dirs=dirs)
        return fingerprint


# 按 (scenario, ontology) 缓存，ontology.yaml + data_engines.yaml + securities.yaml 三 mtime 失效。
_ontology_cache: dict[tuple[str, str, str], tuple[int, int, int, str, dict]] = {}


# ─── 概念属性继承（spec 005）：运行面读时合成，落盘只存 sub_class_of + 收窄 ─────

_ENUM_TYPES = {"string", "number", "integer"}
_RANGE_TYPES = {"number", "integer"}
_PATTERN_TYPES = {"string"}


def _apply_restriction(attr: dict, r: dict) -> tuple[dict, bool]:
    """叠加一层收窄（enum 交集 / min-max 收窄 / pattern 覆盖），返回 (新属性, 是否改变)。"""
    out = dict(attr)
    c = dict(attr.get("constraint") or {})
    changed = False

    enum = r.get("enum")
    if isinstance(enum, list) and enum and attr.get("type") in _ENUM_TYPES and isinstance(c.get("enum"), list) and c["enum"]:
        allowed = {str(v) for v in enum}
        narrowed = [v for v in c["enum"] if str(v) in allowed]
        if narrowed and narrowed != c["enum"]:
            c["enum"] = narrowed
            changed = True

    if attr.get("type") in _RANGE_TYPES:
        lo = [v for v in (c.get("min"), r.get("min")) if v is not None]
        hi = [v for v in (c.get("max"), r.get("max")) if v is not None]
        if lo and max(lo) != c.get("min"):
            c["min"] = max(lo)
            changed = True
        if hi and min(hi) != c.get("max"):
            c["max"] = min(hi)
            changed = True

    pat = r.get("pattern")
    if pat is not None and attr.get("type") in _PATTERN_TYPES:
        if (c.get("pattern") or "") != pat:
            c["pattern"] = pat
            changed = True

    out["constraint"] = c or None
    return out, changed


def resolve_concept_inheritance(data: dict) -> None:
    """把每个概念的 ``attributes`` 就地替换为**有效属性**（自有 ∪ 继承，同名继承优先）。

    运行面（查询 MCP / 约束回溯）拿到的概念属性因此天然完整，无需各自解析继承；
    继承行带 ``inherited_from`` / ``restricted`` 标记，自有行保持原样。
    环与悬空父概念：截断并告警，不抛错（运行面容错优先，与 spec 005 读侧口径一致）。
    """
    concepts = data.get("concepts") if isinstance(data, dict) else None
    if not isinstance(concepts, list):
        return
    by_name = {c.get("name"): c for c in concepts if isinstance(c, dict) and c.get("name")}
    # 内部结构：(属性 dict, 实际声明概念名, 是否被收窄过)；对外只给继承行打标记
    memo: dict[str, list[tuple[dict, str, bool]]] = {}

    def walk(name: str, stack: tuple[str, ...]) -> list[tuple[dict, str, bool]]:
        if name in memo:
            return memo[name]
        concept = by_name.get(name)
        if not isinstance(concept, dict):
            return []
        if name in stack:
            logger.warning("概念继承存在环，已截断: %s", " -> ".join([*stack, name]))
            return []

        parent = str(concept.get("sub_class_of") or "").strip()
        parent_eff: list[tuple[dict, str, bool]] = []
        if parent:
            if parent in by_name:
                parent_eff = walk(parent, (*stack, name))
            else:
                logger.warning("概念 %s 的父概念不存在，已忽略继承: %s", name, parent)

        inherited_names = {a.get("name") for a, _origin, _flag in parent_eff}
        raw_own = concept.get("attributes") if isinstance(concept.get("attributes"), list) else []
        resolved: list[tuple[dict, str, bool]] = [
            (dict(a), name, False) for a in raw_own
            if isinstance(a, dict) and a.get("name") not in inherited_names
        ]
        restrictions = concept.get("attribute_restrictions") if isinstance(concept.get("attribute_restrictions"), dict) else {}
        for raw, origin, flagged in parent_eff:
            r = restrictions.get(raw.get("name"))
            if isinstance(r, dict):
                applied, changed = _apply_restriction(raw, r)
                resolved.append((applied, origin, flagged or changed))
            else:
                resolved.append((raw, origin, flagged))

        memo[name] = resolved
        return resolved

    for c in concepts:
        if isinstance(c, dict) and c.get("name"):
            name = c["name"]
            out = []
            for raw, origin, flagged in walk(name, ()):
                item = dict(raw)
                if origin != name:
                    item["inherited_from"] = origin
                    item["restricted"] = flagged
                out.append(item)
            c["attributes"] = out


_PUBLICATION_CACHE: dict[Path, tuple[tuple[int, int], str]] = {}


def _publication_id(base: Path) -> str:
    """旧目录没有标记。只读运行进程不参与恢复，不返回发布中的文件组合。

    按 (mtime_ns, size) 缓存发布标记；发布中/缺失态不缓存，保证 pending 状态立即拒绝。
    """
    path = base / ".publication.json"
    try:
        st = path.stat()
    except FileNotFoundError:
        _PUBLICATION_CACHE.pop(base, None)
        return ""
    fingerprint = (st.st_mtime_ns, st.st_size)
    hit = _PUBLICATION_CACHE.get(base)
    if hit and hit[0] == fingerprint:
        return hit[1]
    raw = path.read_text(encoding="utf-8")
    state = json.loads(raw)
    if state.get("pending") is not False or not state.get("id"):
        raise RuntimeError("本体发布尚未完成，请稍后重试")
    publication_id = state["id"]
    _PUBLICATION_CACHE[base] = (fingerprint, publication_id)
    return publication_id


def load_ontology_data(scenario_name: str, ontology_name: str) -> dict:
    """读取一个本体的完整数据（plain dict）。文件不存在返回空结构。

    data_engines / securities 独立文件存在则以其为准，否则回退 ontology.yaml 旧段
    （与 core 读时兼容口径一致）。返回值为缓存共享对象——运行面只读，禁止 mutate。
    """
    base = _ontology_dir(scenario_name, ontology_name)
    yaml_path = base / "ontology.yaml"
    engines_path = base / "data_engines.yaml"
    securities_path = base / "securities.yaml"
    key = (scenario_name, ontology_name, str(base))
    generation = _publication_id(base)
    fp = (_mtime_ns(yaml_path), _mtime_ns(engines_path), _mtime_ns(securities_path), generation)
    hit = _ontology_cache.get(key)
    if hit and hit[:4] == fp:
        return hit[4]

    data = _read_yaml(yaml_path) if yaml_path.exists() else None
    if not isinstance(data, dict):
        data = {}
    if engines_path.exists():
        raw = _read_yaml(engines_path) or {}
        items = raw.get("data_engines", []) if isinstance(raw, dict) else raw
        data["data_engines"] = items or []
    if securities_path.exists():
        raw = _read_yaml(securities_path) or {}
        items = raw.get("securities", []) if isinstance(raw, dict) else raw
        data["securities"] = items or []
    # spec 005：概念属性继承在加载出口一次性合成（运行面只读，不落盘）
    resolve_concept_inheritance(data)
    if _publication_id(base) != generation:
        raise RuntimeError("读取期间本体发布版本发生变化，请重试")
    if base.parent.name == "versions":
        data.setdefault("metadata", {})["deployed_version"] = base.name
    _ontology_cache[key] = (*fp, data)
    return data


def load_ontology_data_by_id(ontology_id: str) -> tuple[dict, str, str]:
    """ontology_id → (data, scenario_name, ontology_name)；本体不存在抛 KeyError。"""
    names = get_ontology_names(ontology_id)
    if names is None:
        raise KeyError(f"本体不存在: ontology_id={ontology_id}")
    return load_ontology_data(*names), names[0], names[1]


def deployed_version_of(scenario_name: str, ontology_name: str) -> str:
    """已部署版本号（ontology.yaml 的 metadata.deployed_version）；缺失/损坏返回空串。

    与身份四元组共用同一读取通道（``_ontology_metadata``，mtime 缓存），
    口径与 core ``repositories/metadata.list_all_ontologies`` 一致（读时派生，不落盘）。
    """
    return str(_ontology_metadata(scenario_name, ontology_name).get("deployed_version") or "")


# ─── 公共函数 manifest ─────────────────────────────────────────────────────────

def load_common_function_entries() -> list[dict]:
    """读取 common_functions/functions.json（不存在/损坏返回 []）。"""
    data = _read_json(COMMON_MANIFEST_PATH)
    return data if isinstance(data, list) else []


def common_manifest_mtime() -> int:
    return _mtime_ns(COMMON_MANIFEST_PATH)


def common_function_code_path(func_name: str) -> Path:
    return COMMON_DIR / f"{func_name}.py"


def ontology_function_code_path(scenario_name: str, ontology_name: str, func_name: str) -> Path:
    return _ontology_dir(scenario_name, ontology_name) / "functions" / f"{func_name}.py"
