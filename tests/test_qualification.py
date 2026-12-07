import json
from pathlib import Path

import pytest

from llm_workflow_eval.platform.packs import load_rubric
from llm_workflow_eval.platform.qualification import evaluate_checks, reference_checks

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
