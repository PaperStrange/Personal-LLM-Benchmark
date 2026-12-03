import asyncio
import threading
import time
from pathlib import Path

import pytest
from inspect_ai import Task
from inspect_ai.dataset import MemoryDataset, Sample
from inspect_ai.hooks import BeforeModelGenerate, ModelRetry
from inspect_ai.model import GenerateConfig
from inspect_ai.scorer import match
from inspect_ai.solver import generate
from inspect_ai.util import LimitExceededError

from llm_workflow_eval.platform import engine
from llm_workflow_eval.platform.budget import BudgetLedger
from llm_workflow_eval.platform.contracts import RunConfig
from llm_workflow_eval.platform.service import BenchmarkService
from llm_workflow_eval.platform.storage import Store
from tests.conftest import ServerHold, local_profile, start_model_server, stop_model_server

# 预算 hook 在 Inspect 的真实调用路径中先于每个模型请求执行：请求发往本地测试模型（llama-cpp-python server）
LIVE_BUNDLE = Path(__file__).resolve().parents[1] / "results/live-probes-2026-12-03/t1-gpt-6-luna-16k-run.bundle.json"
SHORT = "Reply with the single word hello."


def priced(base_url: str):
    # 登记了价格的本地 profile：每个请求都有正的费用上限，经过预算预留
    return local_profile(base_url, id="priced-local", input_price_per_million=1.0, output_price_per_million=1.0,
                         metadata={"temperature": 0, "seed": 0, "bounded_request": True})


def prepare(tmp_path: Path, profile, prompt: str, budget: float, max_tokens: int = 64) -> dict:
    store = Store(tmp_path / "state")
    config = RunConfig(pack_id="t1", provider_id=profile.id, repeats=1, sample_ids=["sample"], budget_usd=budget,
                       max_tokens=max_tokens, timeout_seconds=60)
    run = store.create_run(config)
    attempt = store.create_attempt(run["id"], "sample")
    task = Task(dataset=MemoryDataset([Sample(input=prompt, target="hello", id="sample")]), solver=generate(), scorer=match())
    return {"store": store, "config": config, "run": run, "attempt": attempt, "ledger": BudgetLedger(store), "task": task, "profile": profile}


def execute(case: dict, campaign_id: str | None = None, attempt_id: str | None = None) -> dict:
    run, attempt = case["run"], case["attempt"]
    return engine.execute_sample(case["task"], "sample", profile=case["profile"], config=case["config"], ledger=case["ledger"],
                                 campaign_id=campaign_id or run["campaign_id"], attempt_id=attempt_id or attempt.id,
                                 log_dir=case["store"].root / "logs" / run["id"] / attempt.id, cancelled=lambda: False)


def test_priced_request_is_reserved_settled_and_reaches_the_model_once(tmp_path, local_model):
    case = prepare(tmp_path, priced(local_model.base_url), SHORT, budget=1.0)
    before = local_model.requests()
    result = execute(case)
    assert result["status"] == "completed", result
    assert local_model.requests() == before + 1
    records = case["ledger"].list_reservations(case["run"]["campaign_id"])
    assert [record["status"] for record in records] == ["settled"]
    assert result["usage"]["api_cost_usd"] == pytest.approx(records[0]["actual_nanos"] / 1e9)


def test_exhausted_ledger_blocks_real_dispatch(tmp_path, local_model):
    # 一个请求的上限为 (8192 + 64) / 1e6 美元；campaign 预算不足以覆盖
    case = prepare(tmp_path, priced(local_model.base_url), SHORT, budget=0.001)
    before = local_model.requests()
    result = execute(case)
    assert result["status"] == "budget_stopped", result
    assert local_model.requests() == before
    assert case["ledger"].list_reservations(case["run"]["campaign_id"]) == []


def test_authorization_failure_blocks_real_dispatch(tmp_path, local_model):
    # 导入的 campaign 是只读的：预留抛出错误，请求不会发出
    case = prepare(tmp_path, priced(local_model.base_url), SHORT, budget=1.0)
    imported = BenchmarkService(tmp_path / "state").import_bundle(LIVE_BUNDLE)
    before = local_model.requests()
    result = execute(case, campaign_id=imported["campaign_id"], attempt_id=imported["attempts"][0]["id"])
    assert result["status"] == "budget_stopped", result
    assert "Budget authorization failed" in result["error"] and "read-only" in result["error"]
    assert local_model.requests() == before


def test_lost_connection_dispatches_once_and_retains_reservation(tmp_path):
    # 专用 server 被占住；请求标记为已发送并在 server 排队后终止 server：结果不明，只发送一次，预留保持 uncertain
    process, base_url = start_model_server(tmp_path / "dedicated.log")
    case = prepare(tmp_path, priced(base_url), SHORT, budget=1.0)
    hold = ServerHold(base_url)

    def kill_when_dispatched():
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            if [record["status"] for record in case["ledger"].list_reservations(case["run"]["campaign_id"])] == ["dispatched"]:
                time.sleep(0.5)
                process.kill()
                return
            time.sleep(0.01)

    killer = threading.Thread(target=kill_when_dispatched)
    killer.start()
    try:
        result = execute(case)
    finally:
        killer.join()
        stop_model_server(process)
        hold.release()
    assert result["status"] == "infrastructure_failure", result
    records = case["ledger"].list_reservations(case["run"]["campaign_id"])
    assert [record["status"] for record in records] == ["uncertain"]
    assert case["ledger"].campaign_summary(case["run"]["campaign_id"])["reserved_usd"] == pytest.approx(records[0]["amount_nanos"] / 1e9)


def test_registered_hook_passes_preflight(tmp_path, local_model):
    service = BenchmarkService(tmp_path / "service", profiles=[local_profile(local_model.base_url).model_dump(mode="json")])
    result = service.preflight({"pack_id": "t1", "provider_id": "local-smollm2", "repeats": 1})
    assert not any("budget hook" in error for error in result["errors"])


@pytest.mark.parametrize("cache,retries", [("write", 0), (None, 1)])
def test_hook_refuses_replay_or_retry_before_any_reservation(tmp_path, cache, retries):
    case = prepare(tmp_path, local_profile("http://127.0.0.1:9/v1"), SHORT, budget=1.0)
    ctx = engine.RequestContext(case["ledger"], case["run"]["campaign_id"], case["attempt"].id, case["profile"], case["config"], lambda: False)
    event = BeforeModelGenerate(model_name=case["profile"].model, input=[], tools=[], tool_choice="none",
                                config=GenerateConfig(max_retries=retries, max_tokens=64), cache=cache)
    token = engine._ACTIVE.set(ctx)
    try:
        with pytest.raises(LimitExceededError, match="Replay and automatic retries"):
            asyncio.run(engine._HOOK.on_before_model_generate(event))
    finally:
        engine._ACTIVE.reset(token)
    assert case["ledger"].list_reservations(case["run"]["campaign_id"]) == []


def test_retry_event_is_a_propagating_administrative_stop(tmp_path):
    case = prepare(tmp_path, local_profile("http://127.0.0.1:9/v1"), SHORT, budget=1.0)
    ctx = engine.RequestContext(case["ledger"], case["run"]["campaign_id"], case["attempt"].id, case["profile"], case["config"], lambda: False)
    token = engine._ACTIVE.set(ctx)
    try:
        with pytest.raises(LimitExceededError, match="retries are prohibited"):
            asyncio.run(engine._HOOK.on_model_retry(ModelRetry(model_name=case["profile"].model, attempt=1, wait_time=0.0)))
    finally:
        engine._ACTIVE.reset(token)
    assert ctx.stopped == "budget_stopped"
