"""Exercise fail-closed authorization in Inspect's real dispatch path using mockllm."""
import asyncio
import sqlite3
from types import SimpleNamespace

import pytest
from inspect_ai import Task
from inspect_ai.dataset import MemoryDataset, Sample
from inspect_ai.model import GenerateConfig, ModelOutput, ModelUsage
from inspect_ai.scorer import match
from inspect_ai.solver import generate
from inspect_ai.util import LimitExceededError

from llm_workflow_eval.platform import engine
from llm_workflow_eval.platform.budget import BudgetLedger
from llm_workflow_eval.platform.contracts import ProviderProfile, RunConfig
from llm_workflow_eval.platform.service import BenchmarkService
from llm_workflow_eval.platform.storage import Store


@pytest.fixture
def execution(tmp_path, monkeypatch):
    store = Store(tmp_path / "state")
    config = RunConfig(pack_id="t1", provider_id="mock", repeats=1, sample_ids=["sample"],
                       budget_usd=1, max_tokens=10, timeout_seconds=5, evidence_class="simulation")
    run = store.create_run(config)
    attempt = store.create_attempt(run["id"], "sample")
    ledger = BudgetLedger(store)
    profile = ProviderProfile(id="mock", model="mockllm/model", kind="mock", offline=True, max_input_tokens=1024)
    task = Task(dataset=MemoryDataset([Sample(input="Say hello", target="hello", id="sample")]),
                solver=generate(), scorer=match())
    calls = []
    original_get_model = engine.get_model
    outcome = {"error": None}

    async def output(_input, _tools, _choice, generate_config):
        calls.append(generate_config)
        if outcome["error"] is not None:
            raise outcome["error"]
        result = ModelOutput.from_content(model="mockllm/model", content="hello")
        result.usage = ModelUsage(input_tokens=5, output_tokens=1, total_tokens=6)
        return result

    def counting_model(*args, **kwargs):
        kwargs["custom_outputs"] = output
        return original_get_model(*args, **kwargs)

    monkeypatch.setattr(engine, "get_model", counting_model)

    def execute():
        return engine.execute_sample(task, "sample", profile=profile, config=config, ledger=ledger,
            campaign_id=run["campaign_id"], attempt_id=attempt.id,
            log_dir=store.root / "logs" / run["id"] / attempt.id, cancelled=lambda: False)

    return SimpleNamespace(store=store, config=config, run=run, attempt=attempt, ledger=ledger,
                           profile=profile, calls=calls, outcome=outcome, execute=execute)


def test_exhausted_ledger_blocks_real_inspect_dispatch(execution, monkeypatch):
    first = execution.ledger.reserve(execution.run["campaign_id"], 1)
    execution.ledger.settle(first, 1)
    # The transport remains mockllm (no paid calls); inject the positive charge
    # bound that a priced provider would supply into the actual authorization path.
    monkeypatch.setattr(engine, "request_bound", lambda _profile, _config: .1)
    result = execution.execute()
    assert result["status"] == "budget_stopped", result
    assert execution.calls == []
    assert len(execution.ledger.list_reservations(execution.run["campaign_id"])) == 1


@pytest.mark.parametrize("method", ["reserve", "mark_dispatched"])
def test_ledger_failure_blocks_real_inspect_dispatch(execution, monkeypatch, method):
    def broken(*args, **kwargs):
        raise sqlite3.OperationalError("simulated ledger storage failure")
    monkeypatch.setattr(execution.ledger, method, broken)
    result = execution.execute()
    assert result["status"] == "budget_stopped", result
    assert execution.calls == []
    assert "Budget authorization failed" in result["error"]


def test_timeout_dispatches_once_and_retains_reservation(execution, monkeypatch):
    monkeypatch.setattr(engine, "request_bound", lambda _profile, _config: .4)
    execution.outcome["error"] = TimeoutError("ambiguous transport timeout")
    result = execution.execute()
    assert result["status"] == "infrastructure_failure", result
    assert len(execution.calls) == 1
    assert execution.calls[0].max_retries == 0
    records = execution.ledger.list_reservations(execution.run["campaign_id"])
    assert len(records) == 1
    assert records[0]["status"] == "uncertain"
    assert execution.ledger.campaign_summary(execution.run["campaign_id"])["reserved_usd"] == .4


@pytest.mark.parametrize("missing", [False, True])
def test_missing_or_disabled_hook_fails_preflight(tmp_path, monkeypatch, missing):
    service = BenchmarkService(tmp_path / "service")
    if missing:
        monkeypatch.setattr(engine, "_HOOK", None)
    else:
        monkeypatch.setattr(engine._HOOK, "enabled", lambda: False)
    result = service.preflight({"pack_id": "t1", "provider_id": "mock", "mode": "offline", "repeats": 1})
    assert result["ok"] is False
    assert any("budget hook" in error for error in result["errors"])


@pytest.mark.parametrize("cache,retries", [(True, 0), (False, 1)])
def test_hook_propagates_limit_error_for_replay_or_retry(execution, cache, retries):
    ctx = engine.RequestContext(execution.ledger, execution.run["campaign_id"], execution.attempt.id,
                                execution.profile, execution.config, lambda: False)
    token = engine._ACTIVE.set(ctx)
    try:
        with pytest.raises(LimitExceededError, match="Replay and automatic retries"):
            asyncio.run(engine._HOOK.on_before_model_generate(SimpleNamespace(cache=cache, config=GenerateConfig(max_retries=retries), input=[])))
    finally:
        engine._ACTIVE.reset(token)
    assert execution.calls == []
    assert execution.ledger.list_reservations(execution.run["campaign_id"]) == []


def test_retry_event_is_a_propagating_administrative_stop(execution):
    ctx = engine.RequestContext(execution.ledger, execution.run["campaign_id"], execution.attempt.id,
                                execution.profile, execution.config, lambda: False)
    token = engine._ACTIVE.set(ctx)
    try:
        with pytest.raises(LimitExceededError, match="retries are prohibited"):
            asyncio.run(engine._HOOK.on_model_retry(SimpleNamespace()))
    finally:
        engine._ACTIVE.reset(token)
    assert ctx.stopped == "budget_stopped"
