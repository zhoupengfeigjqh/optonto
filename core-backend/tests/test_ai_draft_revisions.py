"""AI 初稿事后修改（人工排除）解析、绑定与继承的单元测试。"""
import json

import pytest

from errors import UnprocessableError
from services import ai_draft_revisions as revisions
from services.draft_contract import contract

UNKNOWN_MSG = "待排除公理不在当前稿的冲突定位结果中，请重新打开初稿"
PARENT_MSG = "排除公理需基于原稿生成新稿"
EDIT_MSG = "排除公理需基于原稿生成新稿；修改问题后请重新生成"
DUPLICATE_MSG = "同一公理不能重复排除"


def _candidate(signature, **overrides):
    row = {
        "signature": signature, "axiom_id": "ax-1", "kind": "restriction",
        "text": "订单 ⊑ ∀产生.排产任务（至多一个）", "sources": ["CQ1"],
        "locked": True, "origin": "user_question",
    }
    row.update(overrides)
    return row


def _parent_snapshot(candidates=None, groups=None):
    return {"conflict": {"code": "inconsistent", "complete": True,
                         "candidates": list(candidates or []),
                         "groups": list(groups or [])}}


def _parent_request(exclusions=None):
    return {"exclusions": list(exclusions or [])}


def _excluded(signature, reason="wrong_source", note="", source_run_id="parent-a"):
    return {
        "signature": signature, "axiom_id": "ax-1", "kind": "restriction",
        "text": "订单 ⊑ ∀产生.排产任务（至多一个）", "sources": ["CQ1"],
        "locked": False, "origin": "ai_inferred",
        "reason": reason, "note": note, "source_run_id": source_run_id,
    }


# ─── 解析矩阵 ────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("raw", [None, "", [], {}])
def test_parse_empty_values_return_empty_list(raw):
    assert revisions.parse_exclusions(raw) == []


def test_parse_accepts_json_string_and_list_and_dedupes_identical():
    rows = [{"signature": "s1", "reason": "business_changed", "note": "业务已变更"},
            {"signature": "s2", "reason": "other", "note": "人工判断"}]
    assert revisions.parse_exclusions(rows) == rows
    text = json.dumps(rows, ensure_ascii=False)
    assert revisions.parse_exclusions(text) == rows
    duplicated = rows + [{"signature": "s1", "reason": "business_changed", "note": "业务已变更"}]
    assert revisions.parse_exclusions(duplicated) == rows
    assert revisions.parse_exclusions('  [ ] ') == []


def test_parse_validation_messages():
    cases = [
        ("{bad", "exclusions 必须是有效 JSON 数组"),
        ({"signature": "s1"}, "exclusions 必须是有效 JSON 数组"),
        ('{"signature": "s1"}', "exclusions 必须是有效 JSON 数组"),
        (["s1"], "exclusions 第 1 项缺少公理签名或排除原因"),
        ([{"signature": "", "reason": "wrong_source"}], "exclusions 第 1 项缺少公理签名或排除原因"),
        ([{"signature": "s1"}], "exclusions 第 1 项缺少公理签名或排除原因"),
        ([{"signature": "s1", "reason": "unknown"}], "exclusions 第 1 项排除原因不支持"),
        ([{"signature": "s1", "reason": "other"}], "排除原因为「其他」时请填写说明"),
        ([{"signature": "s1", "reason": "other", "note": "   "}], "排除原因为「其他」时请填写说明"),
        ([{"signature": "s1", "reason": "wrong_source", "note": "x" * 501}],
         "exclusions 第 1 项说明超过 500 字符"),
        ([{"signature": "s1", "reason": "wrong_source"},
          {"signature": "s1", "reason": "business_changed"}], DUPLICATE_MSG),
        ([{"signature": "s1", "reason": "wrong_source"},
          {"signature": "s1", "reason": "wrong_source", "note": "补充"}], DUPLICATE_MSG),
        ([{"signature": f"s{i}", "reason": "wrong_source"} for i in range(21)],
         "单次最多排除 20 条公理"),
    ]
    for raw, message in cases:
        with pytest.raises(UnprocessableError) as excinfo:
            revisions.parse_exclusions(raw)
        assert str(excinfo.value) == message
        assert excinfo.value.status_code == 422
    boundary = [{"signature": f"s{i}", "reason": "wrong_source"} for i in range(20)]
    assert len(revisions.parse_exclusions(boundary)) == 20
    exact_note = [{"signature": "s1", "reason": "other", "note": "x" * 500}]
    assert revisions.parse_exclusions(exact_note)[0]["note"] == "x" * 500


def test_parse_trims_whitespace_and_ignores_extra_fields():
    parsed = revisions.parse_exclusions([
        {"signature": " s1 ", "reason": " wrong_source ", "note": " 说明 ", "text": "伪造", "locked": False},
    ])
    assert parsed == [{"signature": "s1", "reason": "wrong_source", "note": "说明"}]


# ─── 绑定时服务端元数据优先 ──────────────────────────────────────────────────


def test_bind_exclusions_ignores_client_metadata():
    snapshot = _parent_snapshot([_candidate("s1")])
    submitted = revisions.parse_exclusions([
        {"signature": "s1", "reason": "modeling_error", "note": "关系建反",
         "text": "客户端伪造文本", "locked": False, "sources": ["伪造"],
         "origin": "ai_inferred", "axiom_id": "forged", "source_run_id": "forged-run"},
    ])
    bound = revisions.bind_exclusions(snapshot, {}, submitted, "child-run")
    assert len(bound) == 1
    row = bound[0]
    assert row["signature"] == "s1" and row["text"] == _candidate("s1")["text"]
    assert row["locked"] is True and row["sources"] == ["CQ1"]
    assert row["origin"] == "user_question" and row["axiom_id"] == "ax-1"
    assert row["kind"] == "restriction"
    assert row["reason"] == "modeling_error" and row["note"] == "关系建反"
    assert row["source_run_id"] == "child-run"
    default_row = revisions.bind_exclusions(snapshot, {}, submitted)[0]
    assert default_row["source_run_id"] is None


def test_bind_reads_group_axioms_and_unknown_signatures():
    snapshot = _parent_snapshot(groups=[{"group_id": "g-1", "axioms": [
        _candidate("s2", locked=False, origin="ai_inferred", sources=[])]}])
    bound = revisions.bind_exclusions(snapshot, {}, [
        {"signature": "s2", "reason": "business_changed", "note": ""}])
    assert bound[0]["origin"] == "ai_inferred" and bound[0]["locked"] is False
    with pytest.raises(UnprocessableError) as excinfo:
        revisions.bind_exclusions(snapshot, {}, [
            {"signature": "nope", "reason": "wrong_source", "note": ""}])
    assert str(excinfo.value) == UNKNOWN_MSG
    for empty in ({}, {"conflict": None}, _parent_snapshot()):
        with pytest.raises(UnprocessableError) as excinfo:
            revisions.bind_exclusions(empty, {}, [
                {"signature": "s2", "reason": "wrong_source", "note": ""}])
        assert str(excinfo.value) == UNKNOWN_MSG


def test_bind_rejects_signature_already_inherited():
    snapshot = _parent_snapshot([_candidate("s1")])
    request = _parent_request([_excluded("s1")])
    with pytest.raises(UnprocessableError) as excinfo:
        revisions.bind_exclusions(snapshot, request, [
            {"signature": "s1", "reason": "business_changed", "note": ""}])
    assert str(excinfo.value) == DUPLICATE_MSG


def test_bind_defaults_for_missing_metadata_fields():
    snapshot = _parent_snapshot([{"signature": "s9"}])
    bound = revisions.bind_exclusions(snapshot, {}, [
        {"signature": "s9", "reason": "wrong_source", "note": ""}])
    assert bound[0]["origin"] == "ai_inferred" and bound[0]["locked"] is False
    assert bound[0]["sources"] == [] and bound[0]["text"] == ""


# ─── 继承合并与稳定排序 ──────────────────────────────────────────────────────


def test_merge_inherited_keeps_parent_order_and_dedupes():
    parent = _parent_request([_excluded("s2"), _excluded("s1"), _excluded("s2"),
                              {"signature": ""}, "bad"])
    submitted = [_excluded("s3", source_run_id="child"), _excluded("s1")]
    merged = revisions.merge_inherited(parent, submitted)
    assert [row["signature"] for row in merged] == ["s2", "s1", "s3"]
    assert merged[2]["source_run_id"] == "child"
    assert merged[0]["source_run_id"] == "parent-a"
    assert revisions.merge_inherited(None, submitted)[0]["signature"] == "s3"


def test_effective_exclusions_sorts_by_signature_without_mutation():
    rows = [_excluded("s3"), {"signature": "", "reason": "x"}, _excluded("s1"), "bad"]
    result = revisions.effective_exclusions(rows)
    assert [row["signature"] for row in result] == ["s1", "s3"]
    result[0]["reason"] = "changed"
    assert rows[0]["reason"] == "wrong_source"
    assert revisions.effective_exclusions(None) == []


# ─── prepare_submission 单入口约束 ───────────────────────────────────────────


def test_prepare_submission_requires_parent_and_no_new_inputs():
    snapshot = _parent_snapshot([_candidate("s1")])
    raw = [{"signature": "s1", "reason": "wrong_source"}]
    with pytest.raises(UnprocessableError) as excinfo:
        revisions.prepare_submission(raw=raw, parent_run_id=None, has_new_inputs=False)
    assert str(excinfo.value) == PARENT_MSG
    with pytest.raises(UnprocessableError) as excinfo:
        revisions.prepare_submission(raw=raw, parent_run_id="parent-a", has_new_inputs=True,
                                     parent_snapshot=snapshot, parent_request={})
    assert str(excinfo.value) == EDIT_MSG
    # 新输入校验先于绑定执行：即使签名未知也返回改题提示
    with pytest.raises(UnprocessableError) as excinfo:
        revisions.prepare_submission(raw=[{"signature": "nope", "reason": "wrong_source"}],
                                     parent_run_id="parent-a", has_new_inputs=True,
                                     parent_snapshot=_parent_snapshot(), parent_request={})
    assert str(excinfo.value) == EDIT_MSG


def test_prepare_submission_binds_and_merges_with_inheritance():
    snapshot = _parent_snapshot([_candidate("s1"), _candidate("s2")])
    request = _parent_request([_excluded("s1")])
    result = revisions.prepare_submission(
        raw=json.dumps([{"signature": "s2", "reason": "other", "note": "保留评估"}]),
        parent_run_id="parent-a", has_new_inputs=False, parent_snapshot=snapshot,
        parent_request=request, source_run_id="child-run")
    assert [row["signature"] for row in result["submitted"]] == ["s2"]
    assert [row["signature"] for row in result["exclusions"]] == ["s1", "s2"]
    assert result["exclusions"][0]["source_run_id"] == "parent-a"
    assert result["exclusions"][1]["source_run_id"] == "child-run"
    assert result["exclusions"][1]["note"] == "保留评估"


def test_prepare_submission_inherits_only_when_resubmitting_same_context():
    request = _parent_request([_excluded("s1")])
    inherited = revisions.prepare_submission(
        raw=None, parent_run_id="parent-a", has_new_inputs=False,
        parent_snapshot={}, parent_request=request)
    assert inherited["submitted"] == []
    assert [row["signature"] for row in inherited["exclusions"]] == ["s1"]
    fresh = revisions.prepare_submission(
        raw=[], parent_run_id=None, has_new_inputs=True, parent_request=request)
    assert fresh == {"submitted": [], "exclusions": []}
    edited = revisions.prepare_submission(
        raw=[], parent_run_id="parent-a", has_new_inputs=True, parent_request=request)
    assert edited == {"submitted": [], "exclusions": []}


def test_prepare_submission_empty_ignores_inheritance_without_parent_request():
    result = revisions.prepare_submission(
        raw="", parent_run_id="parent-a", has_new_inputs=False, parent_request=None)
    assert result == {"submitted": [], "exclusions": []}


def test_contract_constants_exposed():
    assert contract.EXCLUSION_REASONS == (
        "business_changed", "wrong_source", "modeling_error", "other")
    assert contract.MAX_EXCLUSIONS == 20 and contract.MAX_EXCLUSION_NOTE == 500
