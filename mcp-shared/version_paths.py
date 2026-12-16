"""Core 与 MCP 共用的本体版本路径契约。"""
import json
from pathlib import Path


def version_path(root: Path, version: str) -> Path:
    if (not isinstance(version, str) or not version or version != version.strip()
            or version.endswith(".") or any(c in version for c in '/\\:*?"<>|\0')):
        raise ValueError("版本号必须是单个有效目录名")
    path = root / "versions" / version
    if path.resolve() != root.resolve() / "versions" / version:
        raise ValueError("版本目录不能是链接")
    return path


def active_dir(root: Path) -> Path:
    """仅未迁移的旧本体沿用根目录。"""
    try:
        meta = json.loads((root / "meta.json").read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return root
    return version_path(root, meta["active_version"]) if "active_version" in meta else root
