"""version_paths 测试：版本路径校验与 active_dir 的 meta.json 缓存失效语义。"""
import json
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import version_paths  # noqa: E402


def test_版本路径拒绝非法版本号(tmp_path):
    for bad in ["", " v1", "v1 ", "v1.", "../x", "a/b", "a\\b", None]:
        with pytest.raises(ValueError, match="版本号"):
            version_paths.version_path(tmp_path, bad)


def test_active_dir_缺字段沿用根目录_显式null返回None(tmp_path):
    root = tmp_path / "onto"
    root.mkdir()
    assert version_paths.active_dir(root) == root               # 无 meta.json
    (root / "meta.json").write_text(json.dumps({"id": "1"}))
    assert version_paths.active_dir(root) == root               # 旧布局缺 active_version
    (root / "meta.json").write_text(json.dumps({"id": "1", "active_version": None}))
    assert version_paths.active_dir(root) is None               # 待构建


def test_active_dir_版本切换后缓存失效(tmp_path):
    root = tmp_path / "onto"
    root.mkdir()
    meta = root / "meta.json"
    meta.write_text(json.dumps({"id": "1", "active_version": "v1.0"}))
    assert version_paths.active_dir(root) == root / "versions" / "v1.0"
    meta.write_text(json.dumps({"id": "1", "active_version": "v2.0"}))
    bumped = meta.stat().st_mtime_ns + 1_000_000_000
    os.utime(meta, ns=(bumped, bumped))
    assert version_paths.active_dir(root) == root / "versions" / "v2.0"
