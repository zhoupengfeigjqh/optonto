"""工具事实（ToolSpec）——发布快照与协议投影的唯一所有者。

core 侧编译 ``params`` 生成发布快照，容器侧再把快照投影成 ``Tool`` 元数据；
此前两处各自解释"一个工具是什么"，字段口径需要人工对齐，且约束冲突在调用点被丢弃。
本模块把这件事收成一个 interface：源数据进来，产出一份完整工具事实，并提供两个出口——
``to_snapshot()`` 给 core 发布面，``to_tool_kwargs()`` / ``project_kwargs()`` 给 MCP 容器。

不变量（与既有契约逐字一致）：
- ``to_snapshot()`` 只产六个工具级字段，不写 ``x-title`` / ``x-category`` / ``x-ontology-scope``，
  也没有 ``outputSchema``（行为/函数的输出契约当前仍在 ``description`` 里）；
- ``project_kwargs()`` 是 ``mcp_app.tool_kwargs()`` 的委托实现：工具级字段是权威值，
  三个 ``x-`` 键和协议 ``title`` 都是**运行时投影**；空值连投影一起清掉；
- ``conflicts`` 是一等字段：约束冲突必须随工具事实返回，由调用方决定如何呈现。
"""

from dataclasses import dataclass

from tool_contract import (
    CATEGORY_BEHAVIOR,
    CATEGORY_KEY,
    SCOPE_KEY,
    TITLE_KEY,
    params_to_input_schema,
    ready_behavior_names,
    with_category,
    with_ontology_scope,
)


def _description(item: dict, ontology_name: str, note: str) -> str:
    parts = [p for p in (item.get("title"), item.get("description")) if p]
    desc = "：".join(parts) if parts else str(item.get("name"))
    return f"{desc}（本体「{ontology_name}」）" + note


@dataclass(frozen=True)
class ToolSpec:
    """一份工具的完整事实；``conflicts`` 不可丢弃，投影不改变权威字段。"""

    name: str
    title: str
    category: str
    ontology_scope: dict
    description: str
    input_schema: dict
    conflicts: tuple[str, ...] = ()

    @classmethod
    def from_item(cls, item: dict, *, ontology_name: str, category: str,
                  note: str, scope: dict, concepts: list[dict]) -> "ToolSpec":
        """本体行为/函数源数据 → 工具事实（编译 inputSchema，保留约束冲突）。"""
        schema, conflicts = params_to_input_schema(
            item.get("params"), concepts, require_ontology_id=True,
        )
        return cls(
            name=str(item.get("name") or ""),
            title=str(item.get("title") or ""),
            category=category,
            ontology_scope={k: v for k, v in (scope or {}).items() if v is not None},
            description=_description(item, ontology_name, note),
            input_schema=schema,
            conflicts=tuple(conflicts),
        )

    @classmethod
    def ready_names(cls, data: dict, category: str) -> set[str] | None:
        """发布就绪名单：仅本体行为有就绪判据，其他类别返回 None（表示不受此闸约束）。"""
        if category == CATEGORY_BEHAVIOR:
            return set(ready_behavior_names(data))
        return None

    def to_snapshot(self) -> dict:
        """core 发布快照形状：只有六个工具级字段，无 ``x-`` 扩展键、无 outputSchema。"""
        return {
            "name": self.name,
            "title": self.title,
            "category": self.category,
            "ontologyScope": dict(self.ontology_scope),
            "description": self.description,
            "inputSchema": self.input_schema,
        }

    @staticmethod
    def project_kwargs(input_schema: dict | None, *, title: str | None = None,
                       category: str | None = None, scope: dict | None = None,
                       supports_title: bool = True) -> dict:
        """工具级字段 → ``Tool(...)`` 元数据：``x-`` 投影 + 协议标题。

        ``supports_title`` 由协议层按 SDK 能力传入；老 SDK 只丢协议标题，平台内部投影照旧。
        """
        schema = dict(input_schema or {"type": "object", "properties": {}})
        if category and scope:
            schema = with_ontology_scope(schema, scope, category)
        elif category:
            schema = with_category(schema, category)
        else:
            for key in (CATEGORY_KEY, SCOPE_KEY):
                schema.pop(key, None)

        kwargs: dict = {"inputSchema": schema}
        name = str(title or "").strip()
        if not name:
            schema.pop(TITLE_KEY, None)
            return kwargs
        schema[TITLE_KEY] = name
        if supports_title:
            kwargs["title"] = name
        return kwargs

    def to_tool_kwargs(self, *, supports_title: bool = True) -> dict:
        """本工具事实的协议投影出口。"""
        return self.project_kwargs(
            self.input_schema, title=self.title, category=self.category,
            scope=self.ontology_scope, supports_title=supports_title,
        )


__all__ = ["ToolSpec"]
