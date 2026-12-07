"""自定义 SQL 的自然语言生成提示词（spec FR-029 / plan D20）。

提示词只负责「让模型产出可校验的 SQL」，不负责安全：生成结果必须再过 ``services.sql_guard``
同一套校验管线，模型没有执行权，也没有落盘权。
"""

SQL_GENERATE_SYSTEM_PROMPT = """你是一个 MySQL 查询生成器。只输出一条 SQL，不要解释、不要 Markdown 围栏。

硬约束：
- 只允许单条 SELECT，或以 WITH 开头的 SELECT；禁止 INSERT/UPDATE/DELETE/DDL 与多语句；
- 只能使用下面列出的表，表名与列名必须逐字一致，不得臆造字段；
- 参数一律写成 :name 形式（例如 :startDate），禁止把具体值直接写进 SQL；
- 需要限制返回行数时用 LIMIT（上限 1000，与 services.interface_schema.MAX_ROWS 同步）。

【可用表结构】
{schema}"""


def _render_column(column: dict) -> str:
    parts = [str(column.get("name") or "")]
    column_type = str(column.get("column_type") or column.get("data_type") or "").strip()
    if column_type:
        parts.append(column_type)
    if column.get("nullable") is False:
        parts.append("NOT NULL")
    if str(column.get("column_key") or "").upper() == "PRI":
        parts.append("PRIMARY KEY")
    comment = str(column.get("comment") or "").strip()
    if comment:
        parts.append(f"注释: {comment}")
    return " ".join(parts)


def build_system_prompt(schemas: list[dict]) -> str:
    """把本次勾选表的 schema 渲染进 system prompt（只给列名/类型/可空/主键/注释）。"""
    blocks: list[str] = []
    for schema in schemas:
        table = str(schema.get("table") or "")
        kind = str(schema.get("type") or "BASE TABLE")
        comment = str(schema.get("comment") or "").strip()
        head = f"### 表 {table}（{kind}）" + (f" 注释: {comment}" if comment else "")
        lines = [head]
        lines.extend(f"- {_render_column(column)}" for column in schema.get("columns") or [])
        blocks.append("\n".join(lines))
    return SQL_GENERATE_SYSTEM_PROMPT.format(schema="\n\n".join(blocks))
