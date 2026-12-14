"""本体版本存档 / 部署落地 / 部署前备份 —— 三种写盘语义的各自实现。

为什么单独成模块：
- ``ontology_versions/{version}/`` 是「已发布的版本存档」，只有合并（save-version）能写；
- ``_backups/{version}-{时间戳}/`` 是「部署前线上快照」，只有部署能写；
- 部署目录是「当前线上」，由版本存档整体替换。

旧实现让部署把备份写进版本存档目录，于是部署 1.3 会把「已发布的 1.2」改写成
部署瞬间的现状——存档被悄悄改写且无法回溯。三种语义分居三个位置后，
「部署不改历史」成为结构性保证，而不是靠调用顺序。

分层（章程 II）：文件读写一律经 ``repositories.fs_store``；本体目录经
``services.get_ontology_dir``（保证 ``ONTO_MARKET_DIR`` 单一来源），延迟导入
以避开包初始化顺序。
"""

import uuid
from functools import wraps
from contextlib import contextmanager
from threading import RLock
from datetime import datetime
from pathlib import Path
from typing import Optional

from repositories import fs_store
from services.ontology_publication import DEPLOY_FILES, publish_files, recover_publication

# 分组锁固定内存用量，同一本体的核心进程读写共享同一把锁。
_locks = tuple(RLock() for _ in range(64))


@contextmanager
def ontology_io(scenario_name: str, ontology_name: str, *, create: bool = False):
    """同一本体的同步操作共享可重入文件锁，不跨 await。"""
    with _locks[hash((scenario_name, ontology_name)) % len(_locks)]:
        base = _ontology_dir(scenario_name, ontology_name)
        if create:
            fs_store.ensure_dir(base)
        elif not fs_store.exists(base):
            yield
            return
        with fs_store.publication_lock(base):
            recover_publication(base)
            yield


def serialized_ontology_io(operation=None, *, create=False):
    def decorate(fn):
        @wraps(fn)
        def run(scenario_name, ontology_name, *args, **kwargs):
            with ontology_io(scenario_name, ontology_name, create=create):
                return fn(scenario_name, ontology_name, *args, **kwargs)
        return run
    return decorate if operation is None else decorate(operation)


def _ontology_dir(scenario_name: str, ontology_name: str) -> Path:
    """本体目录（延迟导入 ``services.get_ontology_dir``，保证路径口径单一）。"""
    from services import get_ontology_dir

    return get_ontology_dir(scenario_name, ontology_name)


def versions_dir(scenario_name: str, ontology_name: str) -> Path:
    """版本存档根目录（与 ontology.yaml 同级）。"""
    return _ontology_dir(scenario_name, ontology_name) / "ontology_versions"


def version_dir(scenario_name: str, ontology_name: str, version: str) -> Path:
    """指定版本的存档目录。"""
    directory = versions_dir(scenario_name, ontology_name) / version
    recover_publication(directory)
    return directory


def backup_root(scenario_name: str, ontology_name: str) -> Path:
    """部署前备份根目录（与版本存档分开）。"""
    return _ontology_dir(scenario_name, ontology_name) / "_backups"


@serialized_ontology_io
def version_exists(scenario_name: str, ontology_name: str, version: str) -> bool:
    """指定版本是否已完整存档（三个文件均存在才算）。"""
    vdir = version_dir(scenario_name, ontology_name, version)
    return all(fs_store.exists(vdir / f) for f in DEPLOY_FILES)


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
    missing = [f for f in DEPLOY_FILES if not fs_store.exists(vdir / f)]
    if missing:
        return {
            "exists": False,
            "stale": True,
            "reason": f"缺少文件：{'、'.join(missing)}",
            "spread_seconds": 0,
        }

    stamps = [fs_store.mtime(vdir / f) for f in DEPLOY_FILES]
    spread = int(max(stamps) - min(stamps))
    if spread > _STALE_SPREAD_SECONDS:
        return {
            "exists": True,
            "stale": True,
            "reason": f"三个文件写入时间相差 {_human_span(spread)}，可能被覆盖或手工拷贝过",
            "spread_seconds": spread,
        }
    return {"exists": True, "stale": False, "reason": "", "spread_seconds": spread}


@serialized_ontology_io
def copy_ontology_to_deploy(scenario_name: str, ontology_name: str, version: str) -> None:
    """把版本目录的三个文件发布到部署目录，并把 ``deployed_version`` 一并写进 ontology.yaml。

    做法：先在部署目录下的临时目录里组装最终产物（复制三文件 → 回刷身份四元组 →
    写 deployed_version），最后逐文件替换，遇到异常时从快照恢复。

    身份回刷放在这里而不是部署后的独立步骤：单独再写一次 yaml 会破坏原子性，
    且会与刚写入的 deployed_version 产生第二次写盘。
    """
    vdir = version_dir(scenario_name, ontology_name, version)
    if not fs_store.exists(vdir):
        raise FileNotFoundError(f"版本目录不存在: {vdir}")

    deploy_dir = fs_store.ensure_dir(_ontology_dir(scenario_name, ontology_name))
    staging = fs_store.ensure_dir(deploy_dir / f".staging-{uuid.uuid4().hex[:8]}")
    try:
        for fname in DEPLOY_FILES:
            if not fs_store.copy_file(vdir / fname, staging / fname):
                raise FileNotFoundError(vdir / fname)

        raw = fs_store.read_yaml(staging / "ontology.yaml")
        raw = raw if isinstance(raw, dict) else {}
        meta = raw.get("metadata")
        meta = meta if isinstance(meta, dict) else {}

        # 身份写入与 save/save-version/改名回刷同一实现（repositories.metadata.stamp_identity）。
        # 仅在注册表能给出 ontology_id 时回刷：否则 stamp 会把 id 写成 None，而身份唯一读取
        # 来源就是 metadata —— 部署完本体会因「身份不可信」整条从清单/路由里消失。
        # 拿不到身份时保留版本存档里的旧值，只更新 deployed_version。
        from repositories.metadata import registry_ids, stamp_identity

        _, registry_ontology_id = registry_ids(scenario_name, ontology_name)
        if registry_ontology_id is not None:
            stamp_identity(meta, scenario_name=scenario_name, ontology_name=ontology_name)
        meta["deployed_version"] = version
        raw["metadata"] = meta
        fs_store.write_yaml(staging / "ontology.yaml", raw)

        publish_files(staging, deploy_dir)
    finally:
        fs_store.delete_tree(staging)


@serialized_ontology_io
def backup_deploy_to_version(
    scenario_name: str, ontology_name: str, version: str
) -> Optional[Path]:
    """把当前部署目录的三个文件备份到 ``_backups/{version}-{时间戳}-{随机}/``，返回备份目录。

    时间戳 + 短随机后缀保证每次备份都留痕、互不覆盖（同一秒连续部署两次也不会撞名）。
    无当前版本可备份时返回 None。
    """
    if not version:
        return None
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    bdir = fs_store.ensure_dir(
        backup_root(scenario_name, ontology_name) / f"{version}-{stamp}-{uuid.uuid4().hex[:6]}"
    )

    deploy_dir = _ontology_dir(scenario_name, ontology_name)
    for fname in DEPLOY_FILES:
        fs_store.copy_file(deploy_dir / fname, bdir / fname)
    return bdir
