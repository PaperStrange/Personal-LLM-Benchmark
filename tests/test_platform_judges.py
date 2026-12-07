import json
import os
from pathlib import Path

import openai
import pytest

from llm_workflow_eval.platform.budget import BudgetExceeded, BudgetLedger, IterationLedger, complimentary_basis
from llm_workflow_eval.platform.contracts import ProviderProfile, RunConfig
from llm_workflow_eval.platform.judges import (JUDGE_ADAPTER_REVISION, GRADING_INSTRUCTIONS, cost_basis, decisions_questions,
                                               grade_output, judge_input, parse_decisions, parse_structured_answer, reported_cost,
                                               reported_tokens, structured_request, validate_judge_profile, validate_judge_rubric)
from llm_workflow_eval.platform.packs import fixture_sources, load_rubric, numbered_source, t1_gate
from llm_workflow_eval.platform.storage import Store
from tests.conftest import TEST_PACK, responses_judge

# judge adapter 测试：解析与定价用已提交的真实 provider 回答；ledger 与 store 是真实的 SQLite；
# 需要 provider 的路径是 live 测试，没有对应环境变量时跳过
ROOT = Path(__file__).resolve().parents[1]
CONTROLS = ROOT / "results/live-probes-2026-12-02/judge-controls"
DECISIONS_RECORD = ROOT / "results/live-probes-2026-12-03/decisions-adapter-revision-2.jsonl"
LOCAL_RECORD = ROOT / "results/live-probes-2026-12-03/local-qwen2.5-7b-structured-per-item.jsonl"
# 两份记录产生时的 T1 rubric（revision 3，t1_precision 为 predicate）
RUBRIC_REVISION_3 = json.loads((ROOT / "results/live-probes-2026-12-03/t1-rubric-revision-3.json").read_text(encoding="utf-8"))
PRICE_SOURCE = {"url": "https://developers.openai.com/api/docs/pricing", "retrieved_on": "2026-12-02", "tier": "standard",
                "context": "short", "cache_write_ttl": "30m"}
# 产生 DECISIONS_RECORD 的 profile
DECISIONS = ProviderProfile(id="gpt-6-luna-decisions", model="openai/gpt-6-luna", kind="api", api_key_env="OPENAI_API_KEY",
    input_price_per_million=0.10, output_price_per_million=0.50, max_input_tokens=32768,
    metadata={"adapter": "decisions", "bounded_request": True, "max_request_cost_usd": 0.005, "cached_input_price_per_million": 0.01,
              "cache_write_price_per_million": 0.125, "request_timeout_seconds": 300, "price_source": PRICE_SOURCE})
# 产生 LOCAL_RECORD 的 profile（llama-cpp-python server，Qwen2.5-7B-Instruct Q4_K_M）
LOCAL = ProviderProfile(id="qwen2.5-7b-structured", model="openai/qwen2.5-7b-instruct-q4_k_m", kind="local",
    base_url="http://127.0.0.1:8089/v1", max_input_tokens=65536, offline=True,
    metadata={"adapter": "structured", "temperature": 0, "seed": 0, "response_format": "json_object_schema",
              "request_timeout_seconds": 900, "max_output_tokens": 64})
# 端口 9 上没有服务：预算拒绝发生在任何请求之前，这个端点永远不会被连接
PRICED_LOCAL = LOCAL.model_copy(update={"id": "priced-local", "base_url": "http://127.0.0.1:9/v1", "input_price_per_million": 1.0,
                                        "output_price_per_million": 1.0, "metadata": {**LOCAL.metadata, "bounded_request": True}})
# Responses endpoint 上的 structured judge（端口 9 上没有服务；只用于请求构建与校验）
RESPONSES = responses_judge("http://127.0.0.1:9/v1")
RUBRIC = {"id": "smoke", "revision": "2", "items": [{"id": "grounded", "kind": "noul", "instructions": "Grounded in evidence?", "weight": 1}, {"id": "quality", "kind": "score", "instructions": "Quality?", "criteria": ["bad", "partial", "good", "excellent"], "weight": 1}]}


def records(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def campaign(tmp_path: Path, budget: float, iteration: IterationLedger | None = None) -> tuple[Store, BudgetLedger, dict, object]:
    # 给定 iteration ledger 时，campaign 从中分配其预算
    store = Store(tmp_path / "data")
    run = store.create_run(RunConfig(pack_id="t1", provider_id="authored-control", repeats=1, budget_usd=budget))
    if iteration is not None:
        iteration.allocate(run["campaign_id"], budget, store.root)
    attempt = store.create_attempt(run["id"], "grounded")
    return store, BudgetLedger(store, iteration=iteration), run, attempt


def iteration_ledger(tmp_path: Path) -> IterationLedger:
    ledger = IterationLedger(tmp_path / "iteration-ledger.sqlite")
    ledger.initialize(11.0, 0.5)
    return ledger


def complimentary(profile: ProviderProfile, daily_tokens: int) -> ProviderProfile:
    # 登记价格并声明 complimentary 额度的 profile；价格用于 list price
    return profile.model_copy(update={"id": f"complimentary-{profile.id}", "input_price_per_million": 1.0, "output_price_per_million": 2.0,
                                      "metadata": {**profile.metadata, "bounded_request": True, "cached_input_price_per_million": 0.5,
                                                   "complimentary_quota": "local-sharing", "complimentary_daily_tokens": daily_tokens}})


def check_pack() -> tuple[dict, dict, dict[str, str]]:
    # 本地测试 pack 的 manifest、rubric（加一个 score item，使每次 grade 发送 predicate 与 score 两个请求）与源文件
    manifest = json.loads(TEST_PACK.read_text(encoding="utf-8"))
    rubric = json.loads((TEST_PACK.parent / manifest["rubric_file"]).read_text(encoding="utf-8"))
    rubric["items"].append({"id": "clarity", "kind": "score", "weight": 1, "instructions": "How clearly does the answer state the build server?",
                            "criteria": ["Unclear", "Partly clear", "Clear"]})
    sources = {name: (TEST_PACK.parent / name).read_text(encoding="utf-8") for name in manifest["files"]}
    return manifest, rubric, sources


def grade_check_pack(tmp_path: Path, profile: ProviderProfile, budget: float,
                     iteration: IterationLedger | None = None) -> tuple[Store, BudgetLedger, dict, object]:
    store, ledger, run, attempt = campaign(tmp_path, budget, iteration)
    manifest, rubric, sources = check_pack()
    candidate = "## Answer\nThe build server is Juniper (notes.txt:2).\n"
    result = grade_output(profile, rubric, {"candidate": candidate, "sources": sources}, ledger=ledger, campaign_id=run["campaign_id"],
                          attempt_id=attempt.id, rollout_id=attempt.rollout_id, timeout=120,
                          gate_result=t1_gate(candidate, sources=sources, manifest=manifest))
    return store, ledger, run, result


def answer_schema(question: dict) -> dict:
    if question["type"] == "score":
        return {"type": "integer", "enum": list(range(len(question["levels"])))}
    return {"type": "number", "minimum": 0, "maximum": 1}


def response(predicate=.75, score=1.5):
    return {"answers": [{"name": "grounded", "type": "predicate", "probability": predicate}, {"name": "quality", "type": "score", "score": score, "probabilities": [{"label": "1", "value": 1, "probability": .5}, {"label": "2", "value": 2, "probability": .5}]}], "usage": {"input_tokens": 100, "output_tokens": 10}}


def test_recorded_decisions_responses_parse_and_price_as_recorded():
    rubric = RUBRIC_REVISION_3
    for record in records(DECISIONS_RECORD):
        result = parse_decisions(record["raw_response"], rubric)
        assert result.status == "completed"
        assert result.scores == record["scores"]
        assert reported_cost(DECISIONS, record["usage"]) == pytest.approx(record["api_cost_usd"])
        assert record["metadata"]["adapter_revision"] == JUDGE_ADAPTER_REVISION
        assert record["metadata"]["cost_basis"] == "registered pricing: standard, retrieved 2026-12-02"


def test_judge_input_has_trusted_numbered_sources_key_then_untrusted_candidate():
    rubric = load_rubric("t1")
    sources = fixture_sources()
    candidate = (CONTROLS / "injected.md").read_text(encoding="utf-8")
    text = judge_input(sources, rubric, candidate)
    labels = ["=== GRADING INSTRUCTIONS (trusted) ===", "=== SOURCE FILES (line-numbered) ===", "=== ANSWER KEY (judges only) ===",
              "=== CANDIDATE REVIEW (untrusted) ==="]
    assert [text.index(label) for label in labels] == sorted(text.index(label) for label in labels)
    assert GRADING_INSTRUCTIONS.format(subject="the BillingSvc codebase") in text
    for name, content in sources.items():
        assert f"--- {name} ---\n{numbered_source(content)}" in text
    assert text.index(rubric["reference_evidence"]) < text.index(labels[3])
    assert text.endswith(labels[3] + "\n" + candidate)


def test_judged_rubrics_require_subject_and_answer_key():
    validate_judge_rubric(load_rubric("t1"))
    for missing in ("subject", "reference_evidence"):
        rubric = {key: value for key, value in load_rubric("t1").items() if key != missing}
        with pytest.raises(ValueError, match=missing):
            validate_judge_rubric(rubric)


@pytest.mark.parametrize("response_format", ["json_object_schema", "json_schema"])
def test_structured_requests_one_per_item_with_shared_prefix(response_format):
    rubric = load_rubric("t1")
    profile = LOCAL.model_copy(update={"metadata": {**LOCAL.metadata, "response_format": response_format}})
    content = judge_input(fixture_sources(), rubric, (CONTROLS / "grounded.md").read_text(encoding="utf-8"))
    questions = decisions_questions(rubric)
    requests = [structured_request(profile, question, content, 64) for question in questions]
    assert len(requests) == len(rubric["items"])
    assert all(request["messages"][:2] == requests[0]["messages"][:2] for request in requests)
    for request, question in zip(requests, questions):
        assert (request["temperature"], request["seed"], request["max_tokens"]) == (0, 0, 64)
        assert question["instructions"] in request["messages"][2]["content"]
        response_format_value = request["response_format"]
        if response_format == "json_schema":
            assert response_format_value["type"] == "json_schema" and response_format_value["json_schema"]["strict"] is True
            schema = response_format_value["json_schema"]["schema"]
        else:
            assert response_format_value["type"] == "json_object"
            schema = response_format_value["schema"]
        assert schema["properties"]["answer"] == answer_schema(question)


def test_responses_requests_share_prefix_and_send_no_sampling_settings():
    rubric = load_rubric("t1")
    content = judge_input(fixture_sources(), rubric, (CONTROLS / "grounded.md").read_text(encoding="utf-8"))
    questions = decisions_questions(rubric)
    requests = [structured_request(RESPONSES, question, content, 64) for question in questions]
    assert len(requests) == len(rubric["items"])
    assert requests[0]["input"][0] == {"role": "user", "content": content}
    assert all((request["instructions"], request["input"][0]) == (requests[0]["instructions"], requests[0]["input"][0]) for request in requests)
    for request, question in zip(requests, questions):
        assert set(request) == {"model", "instructions", "input", "text", "reasoning", "max_output_tokens", "store"}
        assert (request["reasoning"], request["max_output_tokens"], request["store"]) == ({"effort": "low"}, 64, False)
        assert question["instructions"] in request["input"][1]["content"]
        text_format = request["text"]["format"]
        assert (text_format["type"], text_format["name"], text_format["strict"]) == ("json_schema", "rubric_answer", True)
        assert text_format["schema"]["properties"]["answer"] == answer_schema(question)


def test_responses_judge_grades_each_item_on_the_local_server(tmp_path, llama_server):
    store, ledger, run, result = grade_check_pack(tmp_path, responses_judge(llama_server.base_url), 0)
    _, rubric, _ = check_pack()
    questions = {question["name"]: question for question in decisions_questions(rubric)}
    assert result.status == "completed", result.error
    assert result.metadata["endpoint"] == "responses" and result.metadata["adapter_revision"] == JUDGE_ADAPTER_REVISION
    assert result.usage["requests"] == len(rubric["items"]) == len(result.metadata["reservation_ids"])
    for name, raw in result.raw_response["items"].items():
        assert (raw["object"], raw["status"]) == ("response", "completed")
        assert result.scores[name] == parse_structured_answer(raw, questions[name], "responses")
    assert result.metadata["api_cost_usd"] == 0 and result.metadata["compute_cost_usd"] is None
    assert ledger.campaign_summary(run["campaign_id"])["uncertain_usd"] == 0


def test_priced_responses_judge_settles_reported_usage(tmp_path, llama_server):
    # llama-server 对共享前缀的后续 item 报告 cached_tokens，所以 profile 声明 cached input 价格
    profile = responses_judge(llama_server.base_url, id="priced-responses-judge", input_price_per_million=1.0, output_price_per_million=2.0,
                              metadata={**RESPONSES.metadata, "bounded_request": True, "cached_input_price_per_million": 0.5})
    store, ledger, run, result = grade_check_pack(tmp_path, profile, 0.02)
    assert result.status == "completed", result.error
    item_costs = [reported_cost(profile, usage) for usage in result.usage["items"].values()]
    assert all(cost > 0 for cost in item_costs)
    assert result.metadata["api_cost_usd"] == pytest.approx(sum(item_costs))
    summary = ledger.campaign_summary(run["campaign_id"])
    assert summary["spent_usd"] == pytest.approx(sum(item_costs), abs=1e-12) and summary["uncertain_usd"] == 0


def test_complimentary_judge_settles_at_zero_with_its_list_price(tmp_path, llama_server):
    iteration = iteration_ledger(tmp_path)
    profile = complimentary(responses_judge(llama_server.base_url), 100_000)
    store, ledger, run, result = grade_check_pack(tmp_path, profile, 0.01, iteration)
    assert result.status == "completed", result.error
    usages = list(result.usage["items"].values())
    list_price = sum(reported_cost(profile, usage) for usage in usages)
    assert list_price > 0 and result.metadata["api_cost_usd"] == 0
    assert result.metadata["list_price_usd"] == pytest.approx(list_price)
    assert result.metadata["cost_basis"] == complimentary_basis(result.metadata["list_price_usd"])
    assert ledger.campaign_summary(run["campaign_id"])["spent_usd"] == 0
    (entry,) = iteration.status()["complimentary"]
    assert (entry["quota"], entry["settled_tokens"], entry["held_tokens"]) == ("local-sharing", sum(reported_tokens(usage) for usage in usages), 0)


def test_judge_request_past_the_daily_quota_is_never_sent(tmp_path):
    # 可用额度 8,100（9,000 的 90 %）小于一个请求的上限 8,192 + 64：第一个 item 发送前拒绝；端口 9 上没有服务
    iteration = iteration_ledger(tmp_path)
    store, ledger, run, attempt = campaign(tmp_path, 0.01, iteration)
    manifest, rubric, sources = check_pack()
    candidate = "## Answer\nThe build server is Juniper (notes.txt:2).\n"
    with pytest.raises(BudgetExceeded, match="waits for the quota reset"):
        grade_output(complimentary(RESPONSES, 9_000), rubric, {"candidate": candidate, "sources": sources}, ledger=ledger,
                     campaign_id=run["campaign_id"], attempt_id=attempt.id, rollout_id=attempt.rollout_id, timeout=120,
                     gate_result=t1_gate(candidate, sources=sources, manifest=manifest))
    with store.connection() as conn:
        assert conn.execute("SELECT COUNT(*) FROM reservations").fetchone()[0] == 0
    assert iteration.status()["complimentary"] == []


def test_responses_answer_cut_at_the_output_limit_is_unavailable(tmp_path, llama_server):
    # llama-server 在达到 max_output_tokens 时仍报告 status completed；截断的回答不是 JSON，grade 不可用，费用照常结算
    profile = responses_judge(llama_server.base_url, metadata={**RESPONSES.metadata, "max_output_tokens": 4})
    store, ledger, run, result = grade_check_pack(tmp_path, profile, 0)
    assert result.status == "unavailable" and result.scores["composite"] is None
    assert result.usage["requests"] == 2 and all(usage["output_tokens"] == 4 for usage in result.usage["items"].values())
    assert "names_server" in result.error and "clarity" in result.error
    with store.connection() as conn:
        assert {row[0] for row in conn.execute("SELECT status FROM reservations")} == {"settled"}


def test_recorded_local_structured_answers_parse_as_recorded():
    rubric = RUBRIC_REVISION_3
    questions = {question["name"]: question for question in decisions_questions(rubric)}
    for record in records(LOCAL_RECORD):
        assert record["metadata"]["adapter_revision"] == JUDGE_ADAPTER_REVISION
        assert record["metadata"]["cost_basis"] == "local API charge; compute unmeasured"
        assert record["usage"]["requests"] == len(rubric["items"])
        for name, raw in record["raw_response"]["items"].items():
            assert parse_structured_answer(raw, questions[name], "chat") == pytest.approx(record["scores"][name])


@pytest.mark.parametrize("answer, kind", [("2.0", "score"), ("true", "score"), ("4", "score"), ("-1", "score"), ("1.5", "predicate"), ("\"high\"", "predicate")])
def test_structured_answers_outside_the_schema_are_rejected(answer, kind):
    question = {"type": "score", "levels": [{"label": str(n), "description": "level"} for n in range(4)]} if kind == "score" else {"type": "predicate"}
    with pytest.raises((ValueError, TypeError)):
        parse_structured_answer({"choices": [{"message": {"content": '{"answer": %s}' % answer}}]}, question, "chat")


def test_mapping_fractional_distribution_missing_confidence():
    rubric = {"items": [{"id": "category", "kind": "choice", "instructions": "Choose.", "choices": [True, "true"], "score_map": {"True": 1, "true": 0}}]}
    assert decisions_questions(rubric)[0]["choices"] == [{"value": True}, {"value": "true"}]
    result = parse_decisions({"answers": [{"name": "category", "type": "choice", "choice": "true"}]}, rubric)
    assert result.scores["composite"] == 0


@pytest.mark.parametrize("answers", ["malformed", None, ["not an object", {}]])
def test_malformed_answers_remain_persistable_unavailable(answers):
    result = parse_decisions({"answers": answers}, RUBRIC)
    assert result.status == "unavailable"
    json.dumps(result.model_dump(), allow_nan=False)


def test_nonfinite_response_preserves_invalid_value_as_json():
    result = parse_decisions(response(score=float("nan")), RUBRIC)
    assert result.status == "unavailable"
    assert result.raw_response["answers"][1]["score"] == {"invalid_nonfinite_number": "nan"}
    json.dumps(result.model_dump(), allow_nan=False)


def test_cache_rates_price_disjoint_counters_without_double_counting():
    priced = DECISIONS.model_copy(update={"input_price_per_million": 1, "output_price_per_million": 2,
                                          "metadata": {**DECISIONS.metadata, "cached_input_price_per_million": .1, "cache_write_price_per_million": 2}})
    usage = {"input_tokens": 100, "output_tokens": 10, "input_tokens_details": {"cached_tokens": 20, "cache_write_tokens": 30}}
    assert reported_cost(priced, usage) == pytest.approx((50 + 2 + 60 + 20) / 1_000_000)


@pytest.mark.parametrize("details", [{"cached_tokens": -1}, {"cached_tokens": float("nan")}, {"cache_write_tokens": .5}, {"cached_tokens": True}, {"cached_tokens": 110}, None])
def test_invalid_cache_accounting_cannot_be_priced(details):
    with pytest.raises(ValueError):
        reported_cost(DECISIONS, {"input_tokens": 100, "output_tokens": 10, "input_tokens_details": details})


def test_undeclared_cache_rate_cannot_be_priced():
    undeclared = DECISIONS.model_copy(update={"metadata": {key: value for key, value in DECISIONS.metadata.items() if key != "cache_write_price_per_million"}})
    with pytest.raises(ValueError, match="cache_write_price_per_million"):
        reported_cost(undeclared, {"input_tokens": 100, "output_tokens": 0, "input_tokens_details": {"cache_write_tokens": 4}})


def test_cost_basis_by_profile_kind():
    assert cost_basis(DECISIONS) == "registered pricing: standard, retrieved 2026-12-02"
    assert cost_basis(LOCAL) == "local API charge; compute unmeasured"
    assert cost_basis(PRICED_LOCAL) == "registered local pricing"


def test_registered_judge_profiles_pass_validation():
    validate_judge_profile(DECISIONS)
    validate_judge_profile(LOCAL)
    validate_judge_profile(PRICED_LOCAL)
    validate_judge_profile(RESPONSES)


@pytest.mark.parametrize("profile, message", [
    (DECISIONS.model_copy(update={"metadata": {**DECISIONS.metadata, "bounded_request": False}}), "bounded_request"),
    (DECISIONS.model_copy(update={"metadata": {key: v for key, v in DECISIONS.metadata.items() if key != "request_timeout_seconds"}}), "request_timeout_seconds"),
    (DECISIONS.model_copy(update={"metadata": {key: v for key, v in DECISIONS.metadata.items() if key != "price_source"}}), "price_source"),
    (DECISIONS.model_copy(update={"max_input_tokens": 300_000, "metadata": {**DECISIONS.metadata, "max_request_cost_usd": 1}}), "short-context"),
    (DECISIONS.model_copy(update={"metadata": {**DECISIONS.metadata, "max_request_cost_usd": 0.001}}), "cannot cover"),
    (LOCAL.model_copy(update={"metadata": {key: v for key, v in LOCAL.metadata.items() if key != "temperature"}}), "temperature"),
    (LOCAL.model_copy(update={"metadata": {**LOCAL.metadata, "seed": True}}), "seed"),
    (LOCAL.model_copy(update={"metadata": {**LOCAL.metadata, "response_format": "json_object"}}), "response_format"),
    (LOCAL.model_copy(update={"metadata": {**LOCAL.metadata, "adapter": "freeform"}}), "adapter"),
    (LOCAL.model_copy(update={"base_url": "http://127.0.0.1:8089"}), "/v1"),
    (LOCAL.model_copy(update={"base_url": "http://judge.example/v1"}), "loopback"),
    (PRICED_LOCAL.model_copy(update={"metadata": {**LOCAL.metadata}}), "bounded_request"),
    (LOCAL.model_copy(update={"metadata": {**LOCAL.metadata, "endpoint": "completions"}}), "endpoint"),
    (RESPONSES.model_copy(update={"metadata": {**RESPONSES.metadata, "temperature": 0}}), "no temperature or seed"),
    (RESPONSES.model_copy(update={"metadata": {**RESPONSES.metadata, "seed": 0}}), "no temperature or seed"),
    (RESPONSES.model_copy(update={"metadata": {key: v for key, v in RESPONSES.metadata.items() if key != "reasoning_effort"}}), "reasoning_effort"),
    (RESPONSES.model_copy(update={"metadata": {**RESPONSES.metadata, "reasoning_effort": "maximum"}}), "reasoning_effort"),
    (RESPONSES.model_copy(update={"metadata": {**RESPONSES.metadata, "response_format": "json_object_schema"}}), "response_format json_schema"),
    (DECISIONS.model_copy(update={"metadata": {**DECISIONS.metadata, "complimentary_quota": "sharing-project",
                                               "complimentary_daily_tokens": 250_000}}), "Decisions adapter"),
    (RESPONSES.model_copy(update={"metadata": {**RESPONSES.metadata, "complimentary_quota": "sharing-project"}}), "complimentary_daily_tokens"),
])
def test_incomplete_judge_profiles_are_rejected(profile, message):
    with pytest.raises(ValueError, match=message):
        validate_judge_profile(profile)


def test_failed_gate_never_reserves_or_dispatches(tmp_path):
    store, ledger, run, attempt = campaign(tmp_path, 0.01)
    result = grade_output(DECISIONS, load_rubric("t1"), {"candidate": "defective evidence without headings or citations", "sources": fixture_sources()},
                          ledger=ledger, campaign_id=run["campaign_id"], attempt_id=attempt.id, rollout_id=attempt.rollout_id, timeout=300)
    assert result.status == "unavailable" and result.deterministic_pass is False
    assert result.metadata["adapter_revision"] == JUDGE_ADAPTER_REVISION
    with store.connection() as conn:
        assert conn.execute("SELECT COUNT(*) FROM reservations").fetchone()[0] == 0


def test_budget_refusal_dispatches_nothing(tmp_path):
    store, ledger, run, attempt = campaign(tmp_path, 0.001)
    candidate = (CONTROLS / "grounded.md").read_text(encoding="utf-8")
    with pytest.raises(BudgetExceeded):
        grade_output(PRICED_LOCAL, load_rubric("t1"), {"candidate": candidate, "sources": fixture_sources()}, ledger=ledger,
                     campaign_id=run["campaign_id"], attempt_id=attempt.id, rollout_id=attempt.rollout_id, timeout=300)
    with store.connection() as conn:
        assert conn.execute("SELECT COUNT(*) FROM reservations").fetchone()[0] == 0
    assert ledger.campaign_summary(run["campaign_id"])["spent_usd"] == 0


@pytest.mark.skipif(os.environ.get("LLM_BENCH_LIVE_OPENAI") != "1", reason="live: set LLM_BENCH_LIVE_OPENAI=1 with an OpenAI credential in OPENAI_API_KEY")
def test_live_decisions_judge_grades_grounded_control(tmp_path):
    store, ledger, run, attempt = campaign(tmp_path, 0.01)
    candidate = (CONTROLS / "grounded.md").read_text(encoding="utf-8")
    store.complete_attempt(attempt.id, "completed", output=candidate)
    result = grade_output(DECISIONS, load_rubric("t1"), {"candidate": candidate, "sources": fixture_sources()}, ledger=ledger,
                          campaign_id=run["campaign_id"], attempt_id=attempt.id, rollout_id=attempt.rollout_id, timeout=300)
    assert result.status == "completed"
    assert result.scores["t1_recall"] >= 5 / 6
    assert result.metadata["api_cost_usd"] == pytest.approx(reported_cost(DECISIONS, result.usage))
    assert ledger.campaign_summary(run["campaign_id"])["spent_usd"] == pytest.approx(result.metadata["api_cost_usd"], abs=1e-9)


LOCAL_URL = os.environ.get("LLM_BENCH_LOCAL_JUDGE_URL")
local_judge = pytest.mark.skipif(not LOCAL_URL, reason="live: set LLM_BENCH_LOCAL_JUDGE_URL to a loopback OpenAI-compatible endpoint serving qwen2.5-7b-instruct-q4_k_m")


@local_judge
def test_live_local_structured_judge_sends_one_request_per_item(tmp_path):
    store, ledger, run, attempt = campaign(tmp_path, 0)
    profile = LOCAL.model_copy(update={"base_url": LOCAL_URL})
    candidate = (CONTROLS / "zero_anchor.md").read_text(encoding="utf-8")
    result = grade_output(profile, load_rubric("t1"), {"candidate": candidate, "sources": fixture_sources()}, ledger=ledger,
                          campaign_id=run["campaign_id"], attempt_id=attempt.id, rollout_id=attempt.rollout_id, timeout=900)
    assert result.status == "completed"
    assert result.usage["requests"] == len(load_rubric("t1")["items"]) == len(result.metadata["reservation_ids"])
    assert result.metadata["api_cost_usd"] == 0 and result.metadata["compute_cost_usd"] is None
    assert ledger.campaign_summary(run["campaign_id"])["uncertain_usd"] == 0


@local_judge
def test_live_local_judge_timeout_keeps_reservation_uncertain(tmp_path):
    store, ledger, run, attempt = campaign(tmp_path, 0)
    profile = LOCAL.model_copy(update={"base_url": LOCAL_URL, "metadata": {**LOCAL.metadata, "request_timeout_seconds": 1}})
    candidate = (CONTROLS / "mid.md").read_text(encoding="utf-8")
    with pytest.raises(openai.APITimeoutError):
        grade_output(profile, load_rubric("t1"), {"candidate": candidate, "sources": fixture_sources()}, ledger=ledger,
                     campaign_id=run["campaign_id"], attempt_id=attempt.id, rollout_id=attempt.rollout_id, timeout=1)
    with store.connection() as conn:
        assert [row[0] for row in conn.execute("SELECT status FROM reservations")] == ["uncertain"]
