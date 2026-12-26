"""离线迁移。停掉旧版写入服务后运行 python migrate_versions.py；成功后可重复运行。"""
import argparse
import json
import shutil
import uuid
from pathlib import Path

from config import ONTO_MARKET_DIR
from repositories import fs_store
from services.ontology_publication import DEPLOY_FILES, STATE, recover_publication
from version_paths import THREADS_DIR_NAME, version_path


def migrate_skills(root: Path, active: str) -> bool:
    """已有技能仅归入生效版本。遇到同名存储冲突时保留两边并中止。"""
    source = root / "skills"
    current = version_path(root, active)
    if not (current / "ontology.yaml").is_file():
        raise RuntimeError(f"生效版本不存在：{current}")
    target = current / "skills"
    if source.is_symlink() or target.is_symlink():
        raise RuntimeError(f"技能路径不能为链接：{root}")
    changed = False
    if source.exists():
        if not source.is_dir() or (target.exists() and any(target.iterdir())):
            raise RuntimeError(f"技能目录冲突：{root}")
        if target.exists():
            target.rmdir()
        source.rename(target)
        changed = True
    for directory in (root / "versions").iterdir():
        if directory.name == THREADS_DIR_NAME:
            continue
        if directory.is_dir() and not directory.is_symlink() and not (directory / "skills").exists():
            (directory / "skills").mkdir()
            changed = True
    return changed


def migrate(root: Path) -> bool:
    marker = root / "meta.json"
    meta = json.loads(marker.read_text(encoding="utf-8-sig"))
    if "active_version" in meta:
        if meta["active_version"] is None:
            return False
        return migrate_skills(root, meta["active_version"])
    recover_publication(root)
    model = fs_store.read_yaml_strict(root / "ontology.yaml")
    active = str((model.get("metadata") or {}).get("deployed_version") or "v1.0")
    target = version_path(root, active)
    old = root / "ontology_versions"
    versions = root / "versions"
    if versions.exists() or any(p.is_symlink() for p in root.rglob("*")):
        raise RuntimeError(f"发现已有 versions 或链接，请核对后迁移：{root}")
    # 在同一文件系统组装，保留迁移前资料，避免同名存档覆盖人工修改。
    backup = root / (".before-versions-" + uuid.uuid4().hex)
    backup.mkdir()
    stage = backup / "staging"
    if old.exists():
        for directory in old.iterdir():
            if directory.is_dir():
                recover_publication(directory)
        shutil.copytree(old, stage)
    current = stage / target.name
    current.mkdir(parents=True, exist_ok=True)
    for name in DEPLOY_FILES:
        src = root / name
        if src.exists():
            fs_store.read_yaml_strict(src)
            shutil.copyfile(src, current / name)
        else:
            key = Path(name).stem
            fs_store.write_yaml(current / name, {key: model.get(key, [])})
    for directory in stage.iterdir():
        if directory.is_dir():
            functions = directory / "functions"
            if (root / "functions").is_dir() and not functions.exists():
                shutil.copytree(root / "functions", functions)
            functions.mkdir(exist_ok=True)
    shutil.copy2(marker, backup / "meta.json")
    stage.rename(versions)
    try:
        fs_store.write_json(marker, {**meta, "active_version": active})
    except Exception:
        versions.rename(stage)
        raise
    for name in (*DEPLOY_FILES, STATE, "functions", "ontology_versions"):
        src = root / name
        if src.exists():
            src.rename(backup / name)
    migrate_skills(root, active)
    return True


def migrate_market(market: Path) -> int:
    count = 0
    for marker in sorted(market.glob("*/*/meta.json")):
        root = marker.parent
        if root.resolve() != root.absolute():
            raise RuntimeError(f"本体路径含链接：{root}")
        with fs_store.publication_lock(root):
            count += migrate(root)
    return count


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--market", type=Path, default=ONTO_MARKET_DIR)
    print("Migrated:", migrate_market(parser.parse_args().market.resolve()))
