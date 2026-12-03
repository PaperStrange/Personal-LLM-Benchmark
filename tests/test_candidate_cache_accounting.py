"""Inspect cache counters exclude uncached input and must be priced separately."""
import asyncio
from types import SimpleNamespace

import pytest
from inspect_ai.model import ModelUsage
from inspect_ai.util import LimitExceededError

from llm_workflow_eval.platform import engine
from llm_workflow_eval.platform.budget import BudgetLedger
from llm_workflow_eval.platform.contracts import ProviderProfile, RunConfig
from llm_workflow_eval.platform.storage import Store


PRICE_SOURCE = {"url": "https://developers.openai.com/api/docs/pricing", "retrieved_on": "2026-12-02", "tier": "standard",
                "context": "short", "cache_write_ttl": "30m"}


def profile(**metadata):
    return ProviderProfile(id="priced", model="openai/example", kind="api", input_price_per_million=2,
        output_price_per_million=4, max_input_tokens=1000, metadata={"bounded_request": True, "price_source": PRICE_SOURCE, **metadata})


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


def setup_context(tmp_path, priced):
    store = Store(tmp_path)
    config = RunConfig(pack_id="t1", provider_id="priced", max_tokens=100)
    run = store.create_run(config)
    attempt = store.create_attempt(run["id"], "sample")
    ledger = BudgetLedger(store)
    reservation = ledger.reserve(run["campaign_id"], engine.request_bound(priced, config), attempt_id=attempt.id)
    ledger.mark_dispatched(reservation)
    ctx = engine.RequestContext(ledger, run["campaign_id"], attempt.id, priced, config, lambda: False,
                                reservation=reservation, reservations=[reservation])
    return ctx, ledger, run


def test_exact_non_overlapping_inspect_cache_usage_is_settled(tmp_path):
    ctx, ledger, run = setup_context(tmp_path, profile(cached_input_price_per_million=.5, cache_write_price_per_million=6))
    usage = ModelUsage(input_tokens=100, input_tokens_cache_read=200, input_tokens_cache_write=50,
                       output_tokens=10, total_tokens=360)
    token = engine._ACTIVE.set(ctx)
    try:
        asyncio.run(engine._HOOK.on_model_usage(SimpleNamespace(usage=usage)))
    finally:
        engine._ACTIVE.reset(token)
    expected = (100 * 2 + 200 * .5 + 50 * 6 + 10 * 4) / 1_000_000
    assert ledger.campaign_summary(run["campaign_id"])["spent_usd"] == pytest.approx(expected)
    assert ledger.campaign_summary(run["campaign_id"])["reserved_usd"] == 0
    assert ctx.usage["api_cost_usd"] == pytest.approx(expected)
    assert ctx.usage["provider_usage"] == [usage.model_dump(mode="json")]


@pytest.mark.parametrize("cache_field", ["input_tokens_cache_read", "input_tokens_cache_write"])
def test_unknown_cache_cost_is_uncertain_and_infrastructure_unscored(tmp_path, cache_field):
    ctx, ledger, run = setup_context(tmp_path, profile())
    usage = ModelUsage(input_tokens=100, output_tokens=10, total_tokens=130, **{cache_field: 20})
    token = engine._ACTIVE.set(ctx)
    try:
        with pytest.raises(LimitExceededError, match="Nonzero cache usage"):
            asyncio.run(engine._HOOK.on_model_usage(SimpleNamespace(usage=usage)))
    finally:
        engine._ACTIVE.reset(token)
    assert ctx.stopped == "infrastructure_failure"
    assert ctx.usage["api_cost_usd"] is None
    assert ctx.usage["provider_usage"] == [usage.model_dump(mode="json")]
    summary = ledger.campaign_summary(run["campaign_id"])
    assert summary["uncertain_usd"] == pytest.approx(.0024)
    assert summary["spent_usd"] == 0
    assert ledger.list_reservations(run["campaign_id"])[0]["status"] == "uncertain"
