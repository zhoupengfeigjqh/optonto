"""阶段分片提示词契约测试（T038）。

覆盖组装顺序、阶段片段互斥、公共函数目录仅阶段4A、阶段6共享规则与检查条目、
占位符/未知阶段缺失报错、按阶段动态 token 估算（SC-001）与存量线程归一后按阶段0组装。
"""

import sys
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest  # noqa: E402

import prompts.stages as stages_module  # noqa: E402
from errors import InternalError  # noqa: E402
from prompts.analysis import ANALYSIS_STABLE_PROMPT, GRILLING_PROMPT  # noqa: E402
from prompts.shared_rules import RULE_CQ_COVERAGE, RULE_INHERITANCE_CHAIN  # noqa: E402
from prompts.stages import STAGES, STAGE_IDS, StageDefinition, build_stage_prompt  # noqa: E402
from services import stage_prompt, stage_state  # noqa: E402

STAGE_MARKERS = {
    "阶段0": "草稿原始 CQ 基准",
    "阶段1A": "父子概念研判",
    "阶段1B": "同名属性跨概念比对表",
    "阶段2A": "SubClassOf 只能来自阶段1A 的研判结论",
    "阶段2B": "对象关系两端连接键必填",
    "阶段3": "行为须标注操作类型（op_type）",
    "阶段4A": "公共函数复用",
    "阶段4B": "双重用途自检",
    "阶段5A": "每个候选只给五项",
    "阶段5B": "规则只能依据一个或多个关联函数的返回值判断",
    "阶段6": "一致性检查报告",
}


def thread_at(stage_id: str, **state_over) -> dict:
    state = {**stage_state.initial_state(), "current_stage": stage_id, **state_over}
    return {"stage_state": state, "messages": []}


def system_prompt(stage_id: str, **kwargs) -> str:
    kwargs.setdefault("catalog_text", "CATALOG_TEXT_MARKER")
    return stage_prompt.build_system_prompt(thread_at(stage_id), **kwargs)


def test_assembly_order_strict():
    prompt = stage_prompt.build_system_prompt(
        thread_at("阶段1B", invalidated_stages=list(STAGE_IDS[3:])),
        grilling=True,
        summary_text="SUMMARY_MARKER",
        ontology_refs_text="\n\nREFS_MARKER",
        draft_refs_text="\n\nDRAFT_MARKER",
        catalog_text="CATALOG_TEXT_MARKER",
    )
    assert prompt.startswith(ANALYSIS_STABLE_PROMPT)
    order = [
        prompt.index(ANALYSIS_STABLE_PROMPT),
        prompt.index("## 当前阶段任务：阶段1B 属性确认"),
        prompt.index("## 当前焦点"),
        prompt.index("REFS_MARKER"),
        prompt.index("DRAFT_MARKER"),
        prompt.index(GRILLING_PROMPT.strip()),
        prompt.index("=== 历史对话摘要"),
        prompt.index("SUMMARY_MARKER"),
    ]
    assert order == sorted(order)
    assert "- 重做状态：本阶段之后的阶段处于失效待重做状态，后续需按顺序逐阶段重做" in prompt
    # 阶段推进行固定口径
    assert "仅处理当前阶段；完成并经用户确认后引导用户导出需求" in prompt


def test_focus_block_without_invalidated_says_none():
    prompt = system_prompt("阶段0")
    assert "- 重做状态：无" in prompt
    assert "- 当前阶段：阶段0 · 领域聚焦" in prompt
    assert "- 单元划分：业务场景与候选 CQ" in prompt


def test_empty_refs_and_draft_not_appended():
    base = system_prompt("阶段1B")
    assert stage_prompt.build_system_prompt(
        thread_at("阶段1B"), ontology_refs_text="", draft_refs_text="", catalog_text="CATALOG_TEXT_MARKER",
    ) == base
    assert "=== 历史对话摘要" not in base
    assert GRILLING_PROMPT.strip() not in base


def test_stage_fragments_are_mutually_exclusive():
    for stage_id in STAGE_IDS:
        prompt = system_prompt(stage_id)
        assert prompt.startswith(ANALYSIS_STABLE_PROMPT)
        assert f"## 当前阶段任务：{stage_id} " in prompt
        for other_id, marker in STAGE_MARKERS.items():
            if other_id == stage_id:
                assert marker in prompt, f"{stage_id} 片段缺少自身标志性语句 {marker}"
            else:
                assert marker not in prompt, f"{stage_id} 系统提示词混入 {other_id} 专属规则 {marker}"


def test_catalog_only_injected_in_stage_4a():
    for stage_id in STAGE_IDS:
        prompt = system_prompt(stage_id)
        if stage_id == "阶段4A":
            assert "CATALOG_TEXT_MARKER" in prompt
            assert "{common_functions_catalog}" not in prompt
        else:
            assert "CATALOG_TEXT_MARKER" not in prompt


def test_stage_4a_default_catalog_reads_platform_catalog():
    with mock.patch("services.function_catalog.common_functions_catalog_text",
                    return_value="- DEFAULT_CATALOG_ENTRY") as patched:
        prompt = stage_prompt.build_system_prompt(thread_at("阶段4A"))
    patched.assert_called_once()
    assert "- DEFAULT_CATALOG_ENTRY" in prompt


def test_stage_6_contains_shared_rules_and_prior_stage_checks():
    prompt = system_prompt("阶段6")
    assert RULE_INHERITANCE_CHAIN in prompt
    assert RULE_CQ_COVERAGE in prompt
    for keyword in ("阶段0", "阶段1A", "阶段1B", "阶段2A", "阶段2B", "阶段3",
                    "阶段4A", "阶段4B", "阶段5A", "阶段5B"):
        assert keyword in prompt
    assert "{RULE_" not in prompt


def test_build_stage_prompt_errors_on_missing_stage_or_catalog_or_residual_placeholder():
    with pytest.raises(InternalError):
        build_stage_prompt("阶段不存在")
    with pytest.raises(InternalError):
        build_stage_prompt("阶段4A", catalog_text=None)

    bad = StageDefinition(
        id="阶段0", name="x", unit="u", goal="g", entry="e", exit="x",
        focus="f", prompt="前缀 {RULE_OBJECT_DIRECTION} {RULE_NOT_DEFINED}",
    )
    with mock.patch.object(stages_module, "get_stage", return_value=bad):
        with pytest.raises(InternalError):
            build_stage_prompt("阶段0")


def test_token_estimate_varies_by_stage_and_meets_budget():
    long_catalog = "- catalog 条目\n" * 40
    with mock.patch("services.function_catalog.common_functions_catalog_text", return_value=long_catalog):
        est_1b = stage_prompt.estimate_system_prompt_tokens(thread_at("阶段1B")["stage_state"])
        est_4a = stage_prompt.estimate_system_prompt_tokens(thread_at("阶段4A")["stage_state"])
        est_4a_again = stage_prompt.estimate_system_prompt_tokens(thread_at("阶段4A")["stage_state"])
        est_4b = stage_prompt.estimate_system_prompt_tokens(thread_at("阶段4B")["stage_state"])
    assert est_1b != est_4a
    assert est_4a > est_1b
    assert est_4a == est_4a_again
    # SC-001：典型阶段（阶段1B/阶段4B）系统提示词（稳定前缀 + 阶段片段 + 焦点）≤ 6,500 tokens
    # 且相对基线 14,042 tokens 下降 ≥ 50%
    for estimate in (est_1b, est_4b):
        assert estimate <= 6500
        assert estimate <= 14042 * 0.5
    # grilling 会追加常量段，估算上升
    est_grill = stage_prompt.estimate_system_prompt_tokens(
        thread_at("阶段1B")["stage_state"], grilling=True,
    )
    assert est_grill > est_1b


def test_normalized_legacy_thread_uses_stage0_fragment_without_full_prompt():
    legacy = {"messages": [{"role": "user", "content": "hi"}]}
    normalized, changed = stage_state.normalize_thread(legacy)
    assert changed is True
    prompt = stage_prompt.build_system_prompt(normalized, catalog_text="CATALOG")
    assert "## 当前阶段任务：阶段0 领域聚焦" in prompt
    assert "## 当前焦点" in prompt
    assert "阶段定稿" not in prompt
    assert STAGE_MARKERS["阶段1B"] not in prompt
    assert STAGE_IDS[1] in prompt  # 阶段总览仍列出全部阶段
