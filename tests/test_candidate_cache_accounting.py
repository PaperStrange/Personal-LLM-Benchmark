import asyncio
import json
from pathlib import Path

import pytest
from inspect_ai.hooks import ModelUsageData
from inspect_ai.model import ModelUsage
from inspect_ai.util import LimitExceededError

from llm_workflow_eval.platform import engine
from llm_workflow_eval.platform.budget import BudgetLedger
from llm_workflow_eval.platform.contracts import ProviderProfile, RunConfig
from llm_workflow_eval.platform.storage import Store

# Inspect 的 cache 计数不含在未缓存输入中，需要分别定价；结算使用两次 live T1 run 记录的 provider usage 与费用
ROOT = Path(__file__).resolve().parents[1]
CACHE_READ_BUNDLE = ROOT / "results/live-probes-2026-12-03/t1-gpt-6-luna-16k-run.bundle.json"
CACHE_WRITE_BUNDLE = ROOT / "results/live-probes-2026-12-02/t1-gpt-6-luna-run.bundle.json"
PRICE_SOURCE = {"url": "https://developers.openai.com/api/docs/pricing", "retrieved_on": "2026-12-02", "tier": "standard",
                "context": "short", "cache_write_ttl": "30m"}


def profile(**metadata):
    return ProviderProfile(id="priced", model="openai/example", kind="api", input_price_per_million=2,
        output_price_per_million=4, max_input_tokens=1000, metadata={"bounded_request": True, "price_source": PRICE_SOURCE, **metadata})


def recorded(path: Path) -> tuple[ProviderProfile, RunConfig, ModelUsage, float]:
    # 记录中的 candidate profile、生成上限、provider usage 与结算费用
    bundle = json.loads(path.read_text(encoding="utf-8"))
    config = bundle["records"]["run"]["config"]
    usage = bundle["records"]["attempts"][0]["usage"]
    candidate = ProviderProfile.model_validate(config["provider_config"]["candidate"])
    run_config = RunConfig(pack_id="t1", provider_id=candidate.id, max_tokens=config["max_tokens"], repeats=1)
    return candidate, run_config, ModelUsage(**usage["provider_usage"][0]), usage["api_cost_usd"]


def test_reservation_uses_highest_declared_input_rate():
    config = RunConfig(pack_id="t1", provider_id="priced", max_tokens=100)
    priced = profile(cached_input_price_per_million=.5, cache_write_price_per_million=6)
    assert engine.request_bound(priced, config) == pytest.approx(.0064)
    with pytest.raises(ValueError, match="cover"):
        engine.request_bound(priced.model_copy(update={"metadata": {**priced.metadata, "max_request_cost_usd": .0024}}), config)


@pytest.mark.parametrize("rate", [None, -1, float("inf"), True, "unknown"])
def test_invalid_cache_rate_fails_before_reservation(rate):
    config = RunConfig(pack_id="t1", provider_id="priced", max_tokens=100)
    with pytest.raises(ValueError, match="finite nonnegative"):
        engine.request_bound(profile(cache_write_price_per_million=rate), config)


def setup_context(tmp_path, priced: ProviderProfile, config: RunConfig):
    store = Store(tmp_path)
    run = store.create_run(config)
    attempt = store.create_attempt(run["id"], "sample")
    ledger = BudgetLedger(store)
    reservation = ledger.reserve(run["campaign_id"], engine.request_bound(priced, config), attempt_id=attempt.id)
    ledger.mark_dispatched(reservation)
    ctx = engine.RequestContext(ledger, run["campaign_id"], attempt.id, priced, config, lambda: False,
                                reservation=reservation, reservations=[reservation])
    return ctx, ledger, run


def report(ctx, candidate: ProviderProfile, usage: ModelUsage) -> None:
    token = engine._ACTIVE.set(ctx)
    try:
        asyncio.run(engine._HOOK.on_model_usage(ModelUsageData(model_name=candidate.model, usage=usage, call_duration=1.0)))
    finally:
        engine._ACTIVE.reset(token)


@pytest.mark.parametrize("bundle", [CACHE_READ_BUNDLE, CACHE_WRITE_BUNDLE], ids=["cache-read", "cache-write"])
def test_recorded_inspect_cache_usage_settles_the_recorded_cost(tmp_path, bundle):
    candidate, config, usage, cost = recorded(bundle)
    ctx, ledger, run = setup_context(tmp_path, candidate, config)
    report(ctx, candidate, usage)
    assert ledger.campaign_summary(run["campaign_id"])["spent_usd"] == pytest.approx(cost)
    assert ledger.campaign_summary(run["campaign_id"])["reserved_usd"] == 0
    assert ctx.usage["api_cost_usd"] == pytest.approx(cost)
    assert ctx.usage["provider_usage"] == [usage.model_dump(mode="json")]
    assert ctx.usage["cost_basis"] == "registered pricing: standard, retrieved 2026-12-02"


@pytest.mark.parametrize("bundle, rate", [(CACHE_READ_BUNDLE, "cached_input_price_per_million"),
                                          (CACHE_WRITE_BUNDLE, "cache_write_price_per_million")], ids=["cache-read", "cache-write"])
def test_undeclared_cache_rate_leaves_the_reservation_uncertain(tmp_path, bundle, rate):
    candidate, config, usage, _ = recorded(bundle)
    candidate = candidate.model_copy(update={"metadata": {key: value for key, value in candidate.metadata.items() if key != rate}})
    ctx, ledger, run = setup_context(tmp_path, candidate, config)
    with pytest.raises(LimitExceededError, match="Nonzero cache usage"):
        report(ctx, candidate, usage)
    assert ctx.stopped == "infrastructure_failure"
    assert ctx.usage["api_cost_usd"] is None
    assert ctx.usage["provider_usage"] == [usage.model_dump(mode="json")]
    summary = ledger.campaign_summary(run["campaign_id"])
    assert summary["uncertain_usd"] == pytest.approx(engine.request_bound(candidate, config))
    assert summary["spent_usd"] == 0
    assert ledger.list_reservations(run["campaign_id"])[0]["status"] == "uncertain"
