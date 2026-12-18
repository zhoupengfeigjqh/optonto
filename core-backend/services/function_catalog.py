"""可用函数名册（本体函数 ∪ 公共函数）——``related_functions`` 合法取值域的**唯一口径**。

此前「公共函数清单」在 ``routers/functions.py``、``routers/rules.py``、``routers/common_functions.py``
三处各读一遍 ``common_functions/functions.json``，同一份事实三处解析、口径靠人工对齐。
本模块把读取与「本体函数 ∪ 公共函数」的并集收口到业务层一处，路由只做调用。

分层（章程 II）：本模块属业务层；文件读写经数据访问层 ``repositories.fs_store``。
"""

import json

from config import DATA_DIR
from repositories import fs_store
from services.rule_design import field_paths, resolve_field

# 公共函数目录与清单（平台通用算力名册；缺失/损坏按空清单降级，口径同 fs_store.read_json）
COMMON_FUNCTIONS_DIR = DATA_DIR / "common_functions"
COMMON_FUNCTIONS_MANIFEST = COMMON_FUNCTIONS_DIR / "functions.json"


def read_common_functions() -> list[dict]:
    """公共函数完整元数据清单（列表接口与名称集合共用同一读取口径）。"""
    data = fs_store.read_json(COMMON_FUNCTIONS_MANIFEST, default=[])
    return data if isinstance(data, list) else []


def common_function_names() -> set[str]:
    """公共函数名集合（用于跨本体函数查重与规则关联函数取值域）。"""
    return {e["name"] for e in read_common_functions()
            if isinstance(e, dict) and e.get("name")}


def available_function_names(data) -> set[str]:
    """可用函数全集：本体函数 ∪ 公共函数（``related_functions`` 的合法取值域）。"""
    return {f.name for f in data.functions if f.name} | common_function_names()


def _signature(schema: dict, *, is_input: bool) -> str:
    """与规则设计共用字段路径；必填性取自字段所在对象（含数组元素）。"""
    fields = []
    for path in field_paths(schema):
        node = resolve_field(schema, path)
        if not node:
            continue
        kind = node.get('type') or '未声明类型'
        items = node.get('items')
        if kind == 'array' and isinstance(items, dict) and items.get('type'):
            kind = f"array<{items['type']}>"
        text = f"{path}: {kind}"
        if is_input:
            parent_path, _, name = path.rpartition('.')
            parent = resolve_field(schema, parent_path) if parent_path else schema
            required = (parent or {}).get('required')
            text += ' 必填' if isinstance(required, list) and name in required else ' 选填'
        if node.get('title'):
            text += f" {node['title']}"
        if isinstance(node.get('enum'), list) and node['enum']:
            text += ' ' + json.dumps(node['enum'], ensure_ascii=False, separators=(',', ':'))
        fields.append(text)
    if fields:
        return '；'.join(fields)
    if is_input and schema.get('properties') == {}:
        return '无参数'
    if schema.get('type') == 'object':
        return 'object（未声明固定字段）'
    return str(schema.get('type') or '未声明')


def common_functions_catalog_text() -> str:
    """构建每轮复用的公共函数签名，不注入完整 Schema、示例或源码。"""
    lines = []
    for fn in read_common_functions():
        if not isinstance(fn, dict) or not fn.get('name'):
            continue
        lines.append(f"- {fn['name']}（{fn.get('title') or fn['name']}）：{fn.get('description') or '无描述'}")
        for key, label in (('inputSchema', '输入'), ('response', '返回')):
            schema = fn.get(key)
            if isinstance(schema, dict) and schema:
                lines.append(f"  {label}：{_signature(schema, is_input=key == 'inputSchema')}")
    return "\n".join(lines) if lines else "（当前平台未配置公共函数）"


def read_common_function_code(func_name: str) -> str:
    """读取公共函数源码（不存在 → 404）。"""
    from errors import NotFoundError

    code_path = COMMON_FUNCTIONS_DIR / f"{func_name}.py"
    if not fs_store.exists(code_path):
        raise NotFoundError("函数代码文件不存在")
    return fs_store.read_text(code_path)
