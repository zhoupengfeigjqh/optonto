# -*- coding: utf-8 -*-
"""joinData 计算正确性测试：关联方式、多字段键、NULL 语义、字段冲突与失败口径。

锁死五件事：
1. inner / left / right 三种关联方式的行集合；
2. 多字段关联键必须**全部**相等才算匹配；
3. null 语义同 SQL：关联字段为 null/缺失的记录不参与匹配，两侧都是 null 也不匹配；
4. 输出形状：未匹配侧补 null（列集合取该侧字段并集），两侧同名字段右表改名 `_right`；
5. 失败口径：缺关联字段 / 关联方式非法 / 字段不存在 / 参数类型错 → success=false + 错误码。

运行：cd common-function-mcp && python -m pytest tests -q
"""
import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(_REPO_ROOT / "mcp-shared"))

from function_runner import run_function_code  # noqa: E402

_COMMON_DIR = _REPO_ROOT / ".data" / "common_functions"

_LEFT = [
    {"id": 1, "name": "张三", "dept": "A"},
    {"id": 2, "name": "李四", "dept": "B"},
    {"id": 3, "name": "王五", "dept": "A"},
    {"id": 4, "name": "赵六", "dept": None},
]

_RIGHT = [
    {"id": 2, "name": "北京", "score": 90},
    {"id": 3, "name": "上海", "score": 80},
    {"id": 5, "name": "广州", "score": 70},
    {"id": None, "name": "空键", "score": 60},
]


def _run(params: dict) -> dict:
    code_path = _COMMON_DIR / "joinData.py"
    if not code_path.exists():
        pytest.skip(f"{code_path} 不可见时不适用")
    return run_function_code(code_path.read_text(encoding="utf-8"), params)


def _ids(out: dict) -> list:
    return [item["id"] for item in out["data"]["items"]]


def test_内关联只保留匹配记录():
    out = _run({"left": _LEFT, "right": _RIGHT, "on": ["id"]})
    assert out["success"] is True, out
    assert _ids(out) == [2, 3]
    assert out["data"]["count"] == 2


def test_左关联保留全部左记录且右字段补null():
    out = _run({"left": _LEFT, "right": _RIGHT, "on": ["id"], "join_type": "left"})
    assert out["success"] is True, out
    assert _ids(out) == [1, 2, 3, 4]
    items = out["data"]["items"]
    assert items[0]["score"] is None and items[0]["name_right"] is None
    assert items[1]["score"] == 90
    # 左表 null 关联键不参与匹配，但仍作为未匹配左记录保留
    assert items[3]["score"] is None


def test_右关联保留全部右记录且左字段补null():
    out = _run({"left": _LEFT, "right": _RIGHT, "on": ["id"], "join_type": "right"})
    assert out["success"] is True, out
    # 右表 null 关联键的记录同样保留
    assert _ids(out) == [2, 3, 5, None]
    items = out["data"]["items"]
    assert items[2]["name"] is None and items[2]["dept"] is None
    assert items[2]["score"] == 70


def test_同名字段冲突右表改名():
    """左右都有 name：保留左表 name，右表落 name_right（值不丢）；关联字段只留一列"""
    out = _run({"left": _LEFT, "right": _RIGHT, "on": ["id"]})
    row = [item for item in out["data"]["items"] if item["id"] == 2][0]
    assert row["name"] == "李四"
    assert row["name_right"] == "北京"
    assert "id_right" not in row


def test_多字段关联键需全部相等():
    left = [
        {"id": 1, "dept": "A", "v": "L1"},
        {"id": 1, "dept": "B", "v": "L2"},
    ]
    right = [
        {"id": 1, "dept": "B", "v": "R1"},
        {"id": 2, "dept": "A", "v": "R2"},
    ]
    out = _run({"left": left, "right": right, "on": ["id", "dept"]})
    assert out["success"] is True, out
    assert out["data"]["count"] == 1
    assert out["data"]["items"][0]["v"] == "L2"
    assert out["data"]["items"][0]["v_right"] == "R1"


def test_多对多按乘积展开():
    left = [{"id": 1, "l": "a"}, {"id": 1, "l": "b"}]
    right = [{"id": 1, "r": "x"}, {"id": 1, "r": "y"}]
    out = _run({"left": left, "right": right, "on": ["id"]})
    assert out["data"]["count"] == 4


def test_空数据集返回空结果不报错():
    out = _run({"left": [], "right": _RIGHT, "on": ["id"]})
    assert out["success"] is True, out
    assert out["data"] == {"items": [], "count": 0}


@pytest.mark.parametrize("params,code", [
    ({"left": [], "right": [], "on": []}, "KEY_REQUIRED"),
    ({"left": [], "right": [], "on": [""]}, "KEY_REQUIRED"),
    ({"left": [], "right": [], "on": ["id"], "join_type": "full"}, "UNSUPPORTED_JOIN_TYPE"),
    ({"left": _LEFT, "right": _RIGHT, "on": ["nope"]}, "FIELD_NOT_FOUND"),
    ({"left": "x", "right": [], "on": ["id"]}, "INVALID_ARGUMENT"),
    ({"left": [{"id": 1}, "bad"], "right": [], "on": ["id"]}, "INVALID_RECORD"),
])
def test_非法参数判业务失败(params, code):
    out = _run(params)
    assert out["success"] is False
    assert out["error"]["code"] == code


def test_单字段可传字符串():
    out = _run({"left": _LEFT, "right": _RIGHT, "on": "id"})
    assert out["success"] is True, out
    assert out["data"]["count"] == 2
