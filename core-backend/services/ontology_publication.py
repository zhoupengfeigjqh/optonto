"""本体三文件的发布日志。调用方持有本体文件锁；MCP 只读发布代次。"""
import logging
import uuid
from pathlib import Path

from repositories import fs_store

DEPLOY_FILES = ("ontology.yaml", "securities.yaml", "data_engines.yaml")
STATE = ".publication.json"


def _cleanup(snapshot: Path) -> None:
    try:
        fs_store.delete_tree(snapshot)
    except OSError:
        logging.getLogger(__name__).warning("发布已结束，临时快照未清理：%s", snapshot)


def recover_publication(target: Path) -> None:
    """恢复可重复执行，直到整批恢复完成才撤销 pending 标记。"""
    marker = target / STATE
    if not fs_store.exists(marker):
        return
    state = fs_store.read_json(marker)
    if not isinstance(state, dict) or not isinstance(state.get("pending"), bool):
        raise RuntimeError(f"发布记录损坏：{marker}")
    if not state["pending"]:
        return
    snapshot = target / f".rollback-{uuid.UUID(state['id']).hex}"
    previous = state["previous"]
    if not isinstance(previous, list) or not set(previous).issubset(DEPLOY_FILES):
        raise RuntimeError(f"发布快照清单损坏：{marker}")
    for name in previous:
        if not fs_store.exists(snapshot / name):
            raise RuntimeError(f"缺少恢复快照：{snapshot / name}")
    for name in DEPLOY_FILES:
        path = target / name
        if name not in previous:
            fs_store.delete_file(path)
            continue
        original = snapshot / name
        # 保留原始备份，恢复过程中即使再中断仍可重试。
        # 健康检查依赖三份文件的时间跨度，即使内容相同也要恢复原时间戳。
        if (fs_store.exists(path) and fs_store.mtime(path) == fs_store.mtime(original)
                and fs_store.read_bytes(path) == fs_store.read_bytes(original)):
            continue
        temp = snapshot / "restore.tmp"
        if not fs_store.copy_file(original, temp) or not fs_store.replace_file(temp, path):
            raise RuntimeError(f"恢复失败，已保留快照：{snapshot}")
    fs_store.write_json(marker, {"pending": False, "id": uuid.uuid4().hex})
    _cleanup(snapshot)


def publish_files(staging: Path, target: Path) -> None:
    """备份完整后记录 pending，最后一次原子写入标记为整批提交点。"""
    ident = uuid.uuid4().hex
    snapshot = target / f".rollback-{ident}"
    marker = target / STATE
    previous = []
    try:
        for name in DEPLOY_FILES:
            if not fs_store.exists(staging / name):
                raise FileNotFoundError(staging / name)
            if fs_store.copy_file(target / name, snapshot / name):
                previous.append(name)
        fs_store.write_json(marker, {"pending": True, "id": ident, "previous": previous})
    except Exception:
        _cleanup(snapshot)
        raise
    try:
        for name in reversed(DEPLOY_FILES):
            if not fs_store.replace_file(staging / name, target / name):
                raise FileNotFoundError(staging / name)
        fs_store.write_json(marker, {"pending": False, "id": ident})
    except Exception:
        recover_publication(target)
        raise
    _cleanup(snapshot)
