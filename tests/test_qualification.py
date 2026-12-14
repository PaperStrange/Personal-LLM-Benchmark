import json
from pathlib import Path

import pytest

from llm_workflow_eval.platform.budget import IterationLedger
from llm_workflow_eval.platform.packs import gate_for_pack, load_rubric
from llm_workflow_eval.platform.qualification import DEVELOPMENT_ROLES, evaluate_checks, load_controls, reference_checks
from llm_workflow_eval.platform.service import BenchmarkService
from tests.conftest import local_profile, responses_judge

# judge qualification：检查在已提交的真实 judge 回答上复现其结论；过程测试使用真实的本地 server 与 SQLite
ROOT = Path(__file__).resolve().parents[1]
PROBES = ROOT / "results/live-probes-2026-12-02"
# 探测记录使用的旧名字
PROBE_NAMES = {"mid": "partial", "zero_anchor": "anchor-free"}
ITEMS = [item["id"] for item in load_rubric("t1")["items"]]


def probe_records(name: str) -> list[dict]:
    records = [json.loads(line) for line in (PROBES / name).read_text(encoding="utf-8").splitlines()]
    return [{**record, "control": PROBE_NAMES.get(record["control"], record["control"])} for record in records]


@pytest.mark.parametrize("name, failing", [
    ("decisions-adapter-layout.jsonl", {"Q4", "Q6", "Q7"}),
    ("decisions-numbered-layout.jsonl", set()),
    ("local-qwen2.5-7b-structured.jsonl", {"Q2", "Q3", "Q4", "Q5", "Q9"}),
])
def test_checks_reproduce_the_recorded_probe_verdicts(name, failing):
    results = evaluate_checks(probe_records(name), items=ITEMS, development=True)
    assert {result["check"] for result in results if not result["passed"]} == failing
    repeats = {record["repeat"] for record in probe_records(name)}
    assert {result["check"] for result in results} == {f"Q{n}" for n in range(1, 10)}
    assert len([result for result in results if result["check"] == "Q1"]) == len(repeats)


def test_held_out_checks_omit_the_ordering_check_and_an_unavailable_control_fails_its_checks():
    records = [record for record in probe_records("decisions-numbered-layout.jsonl") if record["control"] != "partial"]
    held_out = evaluate_checks(records, items=ITEMS, development=False)
    assert "Q5" not in {result["check"] for result in held_out} and all(result["passed"] for result in held_out)
    first = [dict(record) for record in records if record["repeat"] == 0]
    first[[record["control"] for record in first].index("hollow")]["status"] = "unavailable"
    failed = {result["check"] for result in evaluate_checks(first, items=ITEMS, development=False) if not result["passed"]}
    assert failed == {"Q3", "Q8"}


def test_reference_check_requires_the_top_levels():
    rubric = load_rubric("t1")
    top = {item["id"]: 1.0 for item in rubric["items"]}
    records = [{"control": "reference", "repeat": 0, "status": "completed", "scores": top},
               {"control": "reference", "repeat": 1, "status": "completed", "scores": {**top, "t1_plan": 2 / 3, "t1_precision": 0.4}},
               {"control": "reference", "repeat": 2, "status": "unavailable", "scores": {}}]
    results = reference_checks(records, rubric)
    assert [result["passed"] for result in results] == [True, False, False]
    assert results[1]["detail"] == "below the floor: t1_precision=0.40, t1_plan=0.67"


def test_committed_controls_match_their_manifest_and_the_gate():
    manifest, texts = load_controls("t1")
    graded = [*manifest["development"].values(), *manifest["held_out"].values(), manifest["reference"], manifest["size_probe"]]
    assert all(gate_for_pack(texts[name], "t1")["passed"] for name in graded)
    assert not any(gate_for_pack(texts[name], "t1")["passed"] for name in manifest["null_probes"])
    assert len(texts[manifest["held_out"]["grounded"]].encode()) >= 17_501
    assert manifest["repeats"] == 3 and manifest["rubric_revision"] == "5"


# 本地 judge：经 Responses endpoint 的 llama-server 测试模型；T1 的 judge input 需要远大于默认值的输入上限
def local_judge(base_url: str, **updates):
    return responses_judge(base_url, id="local-t1-judge", max_input_tokens=131072, **updates)


def judge_service(root: Path, judge, iteration: IterationLedger | None = None) -> BenchmarkService:
    candidate = local_profile("http://127.0.0.1:9/v1")
    return BenchmarkService(root, profiles=[candidate.model_dump(mode="json"), judge.model_dump(mode="json")], iteration=iteration)


def test_local_judge_qualification_records_a_verdict_and_preflight_requires_a_qualified_one(tmp_path, llama_server):
    judge = local_judge(llama_server.base_url)
    service = judge_service(tmp_path / "data", judge)
    request = {"pack_id": "t1", "provider_id": "local-smollm2", "judge_profile_id": judge.id, "budget_usd": 0}
    assert any("has no qualified record on pack t1" in error and "latest record: none" in error for error in service.preflight(request)["errors"])
    record = service.store.get_qualification(service.qualify(judge.id, 0)["id"])
    # 135M 的测试模型通不过 development 检查：失败的 repeat 之后不再发送，held-out 集合也不发送
    assert record.status == "disqualified" and record.error is None
    by_check = {(check["set"], check["check"], check["repeat"]): check for check in record.checks}
    assert by_check[("null", "N1", 0)]["passed"] is True
    assert {check["set"] for check in record.checks} <= {"null", "size", "development"}
    repeats = sorted({check["repeat"] for check in record.checks if check["set"] == "development" and check["repeat"] is not None})
    if repeats:
        assert not all(check["passed"] for check in record.checks if check["set"] == "development" and check["repeat"] == repeats[-1])
    else:
        assert by_check[("size", "S1", 0)]["passed"] is False
    assert len(record.grading_ids) == 4 + 1 + len(repeats) * len(DEVELOPMENT_ROLES)
    run = service.store.get_run(record.run_id)
    assert run["status"] == "completed" and run["config"]["evidence_class"] == "authored"
    stored = tmp_path / "data" / "judges" / judge.id / f"{record.id}.json"
    assert json.loads(stored.read_text(encoding="utf-8")) == record.model_dump(mode="json")
    errors = service.preflight(request)["errors"]
    assert any("latest record: disqualified" in error for error in errors)
    # 记录随 qualification run 的 bundle 导出，并在另一个数据目录中导入为只读证据
    exported = json.loads(service.export_bundle(record.run_id, tmp_path / "qualification.json").read_text(encoding="utf-8"))
    assert exported["records"]["qualifications"] == [record.model_dump(mode="json")]
    other = BenchmarkService(tmp_path / "other", profiles=[judge.model_dump(mode="json")])
    assert other.import_bundle(tmp_path / "qualification.json")["read_only"] is True
    assert other.store.list_qualifications(judge.id) == [record]


def test_unreachable_judge_ends_qualification_without_a_verdict(tmp_path):
    # 端口 9 上没有服务：null probes 不发送请求；size probe 的连接错误结束 qualification
    judge = local_judge("http://127.0.0.1:9/v1")
    service = judge_service(tmp_path / "data", judge)
    record = service.store.get_qualification(service.qualify(judge.id, 0)["id"])
    assert record.status == "infrastructure_failure" and "APIConnectionError" in record.error
    assert [check["check"] for check in record.checks] == ["N1"] and record.checks[0]["passed"]
    assert service.store.get_run(record.run_id)["status"] == "infrastructure_failure"


def test_qualification_past_its_budget_stops_before_any_request(tmp_path):
    # 登记价格的 judge 一个请求的上限为 (131,072 × $1 + 64 × $2) / 1e6 ≈ $0.1312，campaign 预算 $0.01 不足；端口 9 从不被连接
    ledger = IterationLedger(tmp_path / "iteration-ledger.sqlite")
    ledger.initialize(11.0, 0.5)
    judge = local_judge("http://127.0.0.1:9/v1", input_price_per_million=1.0, output_price_per_million=2.0,
                        metadata={**responses_judge("http://127.0.0.1:9/v1").metadata, "bounded_request": True})
    service = judge_service(tmp_path / "data", judge, iteration=ledger)
    record = service.store.get_qualification(service.qualify(judge.id, 0.01)["id"])
    assert record.status == "budget_stopped" and record.api_cost_usd == 0
    assert service.ledger.list_reservations(record.campaign_id) == []
    (allocation,) = ledger.status()["allocations"]
    assert allocation["closed_at"] is not None and allocation["returned_nanos"] == 10_000_000
