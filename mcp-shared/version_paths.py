"""Core 与 MCP 共用的本体版本路径契约。"""
import json
from pathlib import Path

DEPLOY_FILES = ("ontology.yaml", "securities.yaml", "data_engines.yaml")
# 按本体分目录保存的对话线程根目录名：versions/threads/{thread_id}/
THREADS_DIR_NAME = "threads"

# meta.json 解析缓存：path → ((mtime_ns, size), meta)。
# active_dir 处于行为/查询热路径，而 .data 常挂在慢文件系统上；读盘+解析一次后按文件指纹复用。
_META_JSON_CACHE: dict[Path, tuple[tuple[int, int], dict]] = {}


def version_path(root: Path, version: str) -> Path:
    if (not isinstance(version, str) or not version or version != version.strip()
            or version.endswith(".") or any(c in version for c in '/\\:*?"<>|\0')):
        raise ValueError("版本号必须是单个有效目录名")
    path = root / "versions" / version
    # 原实现用两次 resolve() 比较来拒绝链接，绑定挂载下每次约 15ms；
    # 版本号已被限制为单个目录名，只需拒绝 versions 容器与版本目录本身为链接。
    if (root / "versions").is_symlink() or path.is_symlink():
        raise ValueError("版本目录不能是链接")
    return path


def _read_meta(path: Path) -> dict:
    """读 meta.json：按 (mtime_ns, size) 缓存解析结果；缺失时抛 FileNotFoundError。"""
    try:
        st = path.stat()
    except FileNotFoundError:
        _META_JSON_CACHE.pop(path, None)
        raise
    fingerprint = (st.st_mtime_ns, st.st_size)
    hit = _META_JSON_CACHE.get(path)
    if hit and hit[0] == fingerprint:
        return hit[1]
    meta = json.loads(path.read_text(encoding="utf-8-sig"))
    if isinstance(meta, dict):
        _META_JSON_CACHE[path] = (fingerprint, meta)
    return meta


def active_dir(root: Path) -> Path | None:
    """旧本体缺字段时沿用根目录；显式 null 表示尚无可读写的版本。"""
    try:
        meta = _read_meta(root / "meta.json")
    except FileNotFoundError:
        return root
    if "active_version" not in meta:
        return root
    return None if meta["active_version"] is None else version_path(root, meta["active_version"])
