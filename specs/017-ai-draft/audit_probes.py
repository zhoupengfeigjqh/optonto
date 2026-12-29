"""从项目根目录执行，使用临时工作区，不联网。输出当前行为，供修复前后比较。"""
import asyncio
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "ai-draft"))

import contract
from app import package, tools
from app.agents import stage_atomize, stage_terms
from app.answer import normalize_answer
from app.axioms import derive_axioms
from app.compiler import compile_answer, compile_graph
from app.context import RunContext
from app.coverage import evaluate_coverage
from app.llm import ModelError
from app.normalizers import adjust_tests_for_decisions
from app.workspace import Workspace, StageError


def probe_rules():
    questions = [{"id": "Q1", "text": "订单必须关联客户，也可以关联设备。", "fingerprint": "f"}]
    atoms = [{"id": "A1", "cq_id": "Q1", "text": "订单必须关联客户"},
             {"id": "A2", "cq_id": "Q1", "text": "订单可以关联设备"}]
    terms = {
        "classes": [dict(label=x, local_name=x, question_ids=["Q1"])
                    for x in ("Order", "Customer", "Machine")],
        "object_properties": [
            dict(local_name=p, label=p, domain="Order", range=o, question_ids=["Q1"], sources=[s])
            for p, o, s in [("customer", "Customer", "A1"), ("machine", "Machine", "A2")]
        ],
    }
    raw = {"axioms": [dict(kind="object_property", subject="Order", predicate=p["local_name"],
                           object=p["range"], sources=p["sources"]) for p in terms["object_properties"]]}
    derived = derive_axioms(raw, terms, atoms, questions)
    print("01 cardinality", [(x["predicate"], x["cardinality"], x["locked"]) for x in derived["axioms"]])

    # 只给出一个候选提议，排除已有公理独立支持该关系的情况。
    proposal = {"clarifications": [dict(question="可使用设备吗？", sources=["A2"], proposal=raw["axioms"][1])]}
    rule = next(x for x in derive_axioms(proposal, terms, atoms, questions)["rules"] if x.get("proposal"))

    def graph(choice):
        result = derive_axioms(proposal, terms, atoms, questions, [dict(rule, choice=choice)])
        answer = normalize_answer(None, terms, result, questions)
        return set(compile_graph(answer, "https://example.org/#"))

    print("02 same triples after confirm/deny", graph("confirm") == graph("deny"))
    fallback = derive_axioms({}, {}, [], questions)["rules"][0]
    decision = dict(fallback, choice="confirm", supplement="machine")
    print("03 fallback", derive_axioms({}, {}, [], questions, [decision])["rules"][0]["supplement"] or "<empty>")
    optional = dict(kind="cardinality", subject="Order", predicate="customer", object="Customer",
                    question_id="Q1", status="decided", decision="optional")
    tests = [dict(question_id="Q2", expression="Order subClassOf customer min 1 Customer")]
    print("04 Q2 tests after Q1 change", len(adjust_tests_for_decisions(
        {"tests": tests}, {"rules": [optional]})["tests"]))
    return questions, atoms, terms, derived


async def probe_stages(root):
    questions, atoms, terms, derived = probe_rules()
    payload = dict(questions=questions, base_uri="https://example.org/#")
    ws = Workspace("final", root)
    ctx = RunContext(payload, ws)
    answer = normalize_answer(None, terms, derived, questions)
    for name, data in [("answer", answer), ("axiom", derived), ("cq_refined_terms", terms),
                       ("atoms", dict(atoms=atoms))]:
        ws.write_json(name + ".json", data)
    xml, ttl = compile_answer(answer, ctx.base_uri)
    ws.write_text("draft.owl", xml)
    ws.write_text("draft.ttl", ttl)
    checks = [dict(tool=k, kind="pass") for k in contract.VALIDATION_ORDER]
    rows = [dict(id=f"Q{i}", coverage=dict(state="covered"),
                 effective_tests=dict(count=i, state="passed" if i else "none")) for i in [1, 0]]
    print("05 one untested", contract.determine_delivery(checks=checks, questions=rows)["delivery_status"])
    print("06 invalid XML coverage", tools.cq_coverage("bad", questions, atoms, terms)["kind"])
    partial_terms = dict(classes=terms["classes"][:1])
    partial_xml, _ = compile_answer(normalize_answer(None, partial_terms, {}, questions), ctx.base_uri)
    print("07 missing atoms", evaluate_coverage(partial_xml, questions, atoms, partial_terms)["questions"]["Q1"]["state"])

    # 在最后一个必要检查返回前模拟取消，确定性地触发提交窗口。
    def check(tool, *_):
        if tool == contract.MANDATORY_TOOLS[-1]:
            ws.request_cancel()
        return dict(tool=tool, kind="pass", code="passed", summary="OK")

    with patch.object(package, "_run_tool_sync", check):
        await package.stage_package(ctx)
    print("08 cancelled/status/downloadable", ws.cancelled(), ws.read_status()["status"], ws.read_status()["downloadable"])
    ctx = RunContext(payload, Workspace("timeout", root))
    ctx.client.chat_json = AsyncMock(side_effect=ModelError("timeout", "timeout"))
    try:
        await stage_atomize(ctx)
    except StageError as error:
        if error.code != "timeout":
            raise
    print("09 calls/retries", ctx.client.chat_json.await_count, ctx.stage_records["atomize"]["retries"])
    try:
        print("10 constraint tail retained", "END" in contract.build_aux_context({"constraints": "X" * 7000 + "END"}))
    except ValueError:
        print("10 oversized constraints rejected")

    ctx = RunContext(dict(payload, mode="custom", options=dict(identification=False, refinement=False)),
                     Workspace("custom", root))
    ctx.ws.write_json("atoms.json", dict(atoms=atoms))
    ctx.client.chat_json = AsyncMock(return_value=dict(candidates=[
        {"name": name, "kind": kind, "from": "A1"}
        for name, kind in [("Order", "class"), ("Customer", "class"), ("customer", "object_property")]
    ]))
    await stage_terms(ctx)
    refined = ctx.ws.read_json("cq_refined_terms.json")
    print("11 bound/unbound", len(refined["object_properties"]), len(refined.get("unbound_properties", [])))


if __name__ == "__main__":
    with TemporaryDirectory() as directory:
        asyncio.run(probe_stages(Path(directory)))
