"""版本保存在 versions 下。当前版本通过原子更新本体 meta.json 切换。"""

import re
from functools import wraps
from contextlib import contextmanager
from threading import RLock
from pathlib import Path

from repositories import fs_store
from services.ontology_publication import DEPLOY_FILES, recover_publication

from version_paths import THREADS_DIR_NAME, active_dir, version_path
from errors import InvalidInputError


def version_number(name: str) -> tuple[int, int]:
    match = re.fullmatch(r"[vV]?(\d+)\.(\d+)", name)
    return tuple(map(int, match.groups())) if match else (0, 0)


# 分组锁固定内存用量，同一本体的核心进程读写共享同一把锁。
_locks = tuple(RLock() for _ in range(64))


@contextmanager
def ontology_io(scenario_name: str, ontology_name: str, *, create: bool = False):
    """同一本体的同步操作共享可重入文件锁，不跨 await。"""
    with _locks[hash((scenario_name, ontology_name)) % len(_locks)]:
        base = ontology_root(scenario_name, ontology_name)
        if create:
            fs_store.ensure_dir(base)
        elif not fs_store.exists(base):
            yield
            return
        with fs_store.publication_lock(base):
            current = active_dir(base)
            if current is not None:
                recover_publication(current)
            yield


def serialized_ontology_io(operation=None, *, create=False):
    def decorate(fn):
        @wraps(fn)
        def run(scenario_name, ontology_name, *args, **kwargs):
            with ontology_io(scenario_name, ontology_name, create=create):
                return fn(scenario_name, ontology_name, *args, **kwargs)
        return run
    return decorate if operation is None else decorate(operation)


def ontology_root(scenario_name: str, ontology_name: str) -> Path:
    """本体注册目录，独立于当前生效版本。"""
    from services import ONTO_MARKET_DIR

    return ONTO_MARKET_DIR / scenario_name / ontology_name


def versions_dir(scenario_name: str, ontology_name: str) -> Path:
    """本体下的版本目录。"""
    return ontology_root(scenario_name, ontology_name) / "versions"


def version_dir(scenario_name: str, ontology_name: str, version: str) -> Path:
    """指定版本的存档目录。"""
    try:
        directory = version_path(ontology_root(scenario_name, ontology_name), version)
    except ValueError as exc:
        raise InvalidInputError(str(exc)) from exc
    recover_publication(directory)
    return directory


def stored_versions(scenario_name: str, ontology_name: str) -> list[str]:
    # versions/threads 是按本体保存对话的目录，不是本体版本存档，必须排除
    return [p.name for p in fs_store.list_dir(versions_dir(scenario_name, ontology_name))
            if p.is_dir() and not p.name.startswith(".") and not p.is_symlink()
            and p.name != THREADS_DIR_NAME]


@serialized_ontology_io
def version_exists(scenario_name: str, ontology_name: str, version: str) -> bool:
    """指定版本是否已完整存档（三个文件均存在才算）。"""
    vdir = version_dir(scenario_name, ontology_name, version)
    return all((vdir / f).is_file() for f in DEPLOY_FILES)


# 三个文件由一次合并同一批写出，写入时间天然接近；跨度超过该秒数说明它们
# 来自不同批次（旧实现会把部署备份覆盖进存档目录，或有人手工拷贝过单个文件）
_STALE_SPREAD_SECONDS = 120


def _human_span(seconds: int) -> str:
    """把秒数写成便于阅读的跨度（天 / 小时 / 分钟 / 秒）。"""
    if seconds >= 86400:
        return f"{seconds // 86400} 天"
    if seconds >= 3600:
        return f"{seconds // 3600} 小时"
    if seconds >= 60:
        return f"{seconds // 60} 分钟"
    return f"{seconds} 秒"


@serialized_ontology_io
def version_health(scenario_name: str, ontology_name: str, version: str) -> dict:
    """版本存档的健康状况：是否齐全、是否像「一次完整合并写出」。

    判据：三个文件的 mtime 跨度。``stale=True`` 表示存档由不同批次拼接而成，
    内容与 metadata 可能互相矛盾（例如 ontology.yaml 是部署备份、securities.yaml
    还是几个月前的），此时应重新执行「本体合并」覆盖它。

    返回 ``{exists, stale, reason, spread_seconds}``；``stale`` 为 True 时
    ``reason`` 是可直接展示给用户的中文说明。
    """
    vdir = version_dir(scenario_name, ontology_name, version)
    missing = [f for f in DEPLOY_FILES if not (vdir / f).is_file()]
    if missing:
        return {
            "exists": False,
            "stale": True,
            "reason": f"缺少文件：{'、'.join(missing)}",
            "spread_seconds": 0,
        }

    stamps = [fs_store.mtime(vdir / f) for f in DEPLOY_FILES]
    spread = int(max(stamps) - min(stamps))
    # 可编辑版本允许单独更新某个文件，时间差只适用于旧的不可编辑存档。
    meta = fs_store.read_json(ontology_root(scenario_name, ontology_name) / "meta.json") or {}
    if spread > _STALE_SPREAD_SECONDS and "active_version" not in meta:
        return {
            "exists": True,
            "stale": True,
            "reason": f"三个文件写入时间相差 {_human_span(spread)}，可能被覆盖或手工拷贝过",
            "spread_seconds": spread,
        }
    return {"exists": True, "stale": False, "reason": "", "spread_seconds": spread}


@serialized_ontology_io
def activate_version(scenario_name: str, ontology_name: str, version: str) -> None:
    """由部署入口校验并解析目标版本后，在同一把锁内切换指针。"""
    root = ontology_root(scenario_name, ontology_name)
    path = root / "meta.json"
    meta = fs_store.read_json(path)
    if not isinstance(meta, dict) or "active_version" not in meta:
        raise InvalidInputError("请先迁移旧版本体目录")
    if not version_exists(scenario_name, ontology_name, version):
        raise InvalidInputError("版本文件不完整")
    meta["active_version"] = version
    fs_store.write_json(path, meta)
