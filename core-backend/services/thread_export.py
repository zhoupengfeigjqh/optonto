"""需求导出业务逻辑（单阶段结束 + 原子落盘）。

在 ``thread_store.mutate_thread`` 写锁临界区内完成全部校验（忙碌 / 版本 / 阶段门禁 /
选中消息 / 本体名与内容 / 版本号），写入需求 markdown 后记录「文件→所属阶段」归属
（``thread["stage_exports"]``，供 modify 失效时清理需求汇总），并在同一临界区内把
``exported_current=true``、``revision += 1`` 与线程状态写回；线程写回失败时回滚文件，
阶段状态保持不变（FR-026）。导出不自动推进阶段，返回 ``next_stage`` 交前端询问。
"""

from __future__ import annotations

from errors import InvalidInputError, NotFoundError, ResourceConflictError
from services import stage_flow, stage_state, thread_store

_CONFLICT_MESSAGE = "线程阶段状态已变化，请刷新后重试"


def _selected_message_content(thread: dict, selected_indices) -> str:
    """校验选中下标并返回所选助手消息正文（恰一条、存在、未删除、非空）。"""
    contents = thread_store.pick_selected_contents(
        thread.get("messages") or [],
        selected_indices,
        exactly_one=True,
        empty_selection_error="请先选中一条助手回复",
        invalid_error="所选内容不可导出",
        empty_content_error="选中的内容为空，无法导出",
    )
    return contents[0]


def _build_markdown(ontology_name: str, content: str, version: str, selected_content: str) -> str:
    lines = [f"# {ontology_name}·{content}", "", f"版本：{version}", ""]
    lines.append("\n## 1\n")
    lines.append(selected_content.strip())
    lines.append("\n")
    return "\n".join(lines)


def _existing_content(thread_id: str, filename: str) -> str | None:
    try:
        return thread_store.get_requirement_file(thread_id, filename)["content"]
    except NotFoundError:
        return None


def _restore_file(thread_id: str, filename: str, previous: str | None) -> None:
    """回滚导出写入的文件：原本存在则恢复原内容，原本不存在则删除。"""
    if previous is None:
        thread_store.delete_requirement_md_quietly(thread_id, filename)
    else:
        thread_store.write_requirement_md(thread_id, filename, previous)


def export_thread(
    thread_id: str,
    *,
    ontology_name,
    content,
    selected_indices,
    revision,
) -> dict:
    """导出一条助手消息为需求文档并结束当前阶段；返回响应体（含 stage_state/next_stage）。"""
    state = {"written_filename": None, "previous_content": None}

    def _mutator(thread: dict):
        stage_flow.assert_idle(thread_id)
        if not isinstance(revision, int) or isinstance(revision, bool) or revision < 0:
            raise InvalidInputError("revision 不合法")
        current_state = thread["stage_state"]
        if revision != current_state["revision"]:
            raise ResourceConflictError(_CONFLICT_MESSAGE)
        if not current_state["intro_shown"]:
            raise InvalidInputError("请先开始本阶段对话")
        if current_state["exported_current"]:
            raise InvalidInputError("当前阶段已导出结束，请进入下一阶段")

        selected_content = _selected_message_content(thread, selected_indices)

        if not isinstance(ontology_name, str) or not isinstance(content, str):
            raise InvalidInputError("本体名与内容均不能为空")
        ontology_name_clean = ontology_name.strip()
        content_clean = content.strip()
        if not ontology_name_clean or not content_clean:
            raise InvalidInputError("本体名与内容均不能为空")
        doc_name = thread_store.build_export_doc_name(ontology_name_clean, content_clean)

        version = str(thread.get("version") or "").strip()
        if not version:
            raise InvalidInputError("版本不能为空（请在创建定稿时填写版本号）")

        markdown_content = _build_markdown(ontology_name_clean, content_clean, version, selected_content)
        filename = f"{doc_name}.md"
        previous = _existing_content(thread_id, filename)
        file_path = thread_store.write_requirement_md(thread_id, filename, markdown_content)
        state["written_filename"] = filename
        state["previous_content"] = previous

        new_state = dict(current_state)
        new_state["exported_current"] = True
        new_state["revision"] = current_state["revision"] + 1
        thread["stage_state"] = new_state
        thread["status"] = "documented"
        exports = thread.get("stage_exports")
        if not isinstance(exports, dict):
            exports = {}
        exports[filename] = new_state["current_stage"]
        thread["stage_exports"] = exports
        result = {
            "message": "文档已生成",
            "path": str(file_path),
            "filename": filename,
            "stage_state": new_state,
            "next_stage": stage_state.next_stage_of(new_state["current_stage"]),
        }
        return result, True

    try:
        return thread_store.mutate_thread(thread_id, _mutator)
    except Exception:
        if state["written_filename"]:
            try:
                _restore_file(thread_id, state["written_filename"], state["previous_content"])
            except Exception:  # 回滚失败不掩盖原始异常
                pass
        raise


__all__ = ["export_thread"]
