import json
import os
from datetime import datetime, timezone
from pathlib import Path

import pytest

from llm_workflow_eval.platform.budget import (BudgetExceeded, BudgetLedger, IterationLedger, TokenRequest, complimentary_quota,
                                               quota_days)
from llm_workflow_eval.platform.contracts import ProviderProfile, RunConfig
from llm_workflow_eval.platform.service import BenchmarkService
from llm_workflow_eval.platform.storage import Store

# iteration ledger 规则：真实的 SQLite 文件，campaign 花费走真实的 BudgetLedger
LIVE_BUNDLE = Path(__file__).resolve().parents[1] / "results/live-probes-2026-12-03/t1-gpt-6-luna-16k-run.bundle.json"


def iteration(tmp_path, cap=11.0, margin=0.5) -> IterationLedger:
    ledger = IterationLedger(tmp_path / "iteration-ledger.sqlite")
    ledger.initialize(cap, margin)
    return ledger


def paid_campaign(tmp_path, ledger: IterationLedger, budget: float) -> tuple[BudgetLedger, str, str]:
    store = Store(tmp_path / "data")
    run = store.create_run(RunConfig(pack_id="t1", provider_id="priced", repeats=1, budget_usd=budget))
    ledger.allocate(run["campaign_id"], budget, store.root)
    attempt = store.create_attempt(run["id"], "sample")
    return BudgetLedger(store, iteration=ledger), run["campaign_id"], attempt.id


@pytest.mark.skipif(bool(os.environ.get("LLM_BENCH_SPEND_LEDGER")), reason="the environment names an iteration ledger")
def test_preflight_requires_the_iteration_ledger_for_paid_profiles(tmp_path):
    candidate = json.loads(LIVE_BUNDLE.read_text(encoding="utf-8"))["records"]["run"]["config"]["provider_config"]["candidate"]
    service = BenchmarkService(tmp_path / "data", profiles=[candidate])
    result = service.preflight({"pack_id": "t1", "provider_id": candidate["id"], "budget_usd": 0.03})
    assert any("LLM_BENCH_SPEND_LEDGER" in error for error in result["errors"])
    # 本地免费 profile 不需要 iteration ledger
    free = service.preflight({"pack_id": "t1", "provider_id": "ollama"})
    assert not any("LLM_BENCH_SPEND_LEDGER" in error for error in free["errors"])


def test_initialize_is_idempotent_and_refuses_other_limits(tmp_path):
    ledger = iteration(tmp_path)
    ledger.initialize(11.0, 0.5)
    with pytest.raises(ValueError, match="different cap"):
        ledger.initialize(12.0, 0.5)
    for cap, margin in [(1.0, 0.0), (1.0, 1.0)]:
        with pytest.raises(ValueError, match="margin"):
            IterationLedger(tmp_path / f"other-{cap}-{margin}.sqlite").initialize(cap, margin)


def test_raising_the_cap_adds_to_what_can_be_allocated(tmp_path):
    ledger = iteration(tmp_path)
    ledger.allocate("a" * 32, 10.5, tmp_path)
    with pytest.raises(BudgetExceeded, match="unallocated"):
        ledger.allocate("b" * 32, 1.0, tmp_path)
    for cap, approval, message in [(11.0, "owner", "must exceed"), (10.0, "owner", "must exceed"), (30.0, " ", "approval note")]:
        with pytest.raises(ValueError, match=message):
            ledger.raise_cap(cap, approval)
    ledger.raise_cap(30.0, "owner, 2026-12-06")
    ledger.allocate("b" * 32, 19.0, tmp_path)
    status = ledger.status()
    assert (status["cap_usd"], status["margin_usd"], status["available_usd"]) == (30.0, 0.5, 0)
    assert [(change["previous_usd"], change["cap_usd"], change["approval"]) for change in status["cap_changes"]] == [(11.0, 30.0, "owner, 2026-12-06")]
    # init 仍然只接受同一组上限与 margin：提高后的上限是现在的上限
    ledger.initialize(30.0, 0.5)
    with pytest.raises(ValueError, match="different cap"):
        ledger.initialize(11.0, 0.5)


def test_uninitialized_ledger_refuses_every_operation(tmp_path):
    ledger = IterationLedger(tmp_path / "empty.sqlite")
    with pytest.raises(ValueError, match="not initialized"):
        ledger.status()
    with pytest.raises(ValueError, match="not initialized"):
        ledger.allocate("a" * 32, 0.1, tmp_path)


def test_external_spend_and_allocations_reduce_what_can_be_allocated(tmp_path):
    ledger = iteration(tmp_path)
    ledger.record_external(0.14, "planning probes", "results/live-probes-2026-12-02/README.md")
    status = ledger.status()
    assert status["available_usd"] == pytest.approx(11.0 - 0.5 - 0.14)
    ledger.allocate("a" * 32, 10.0, tmp_path)
    with pytest.raises(BudgetExceeded, match="unallocated"):
        ledger.allocate("b" * 32, 0.37, tmp_path)
    ledger.allocate("b" * 32, 0.36, tmp_path)
    assert ledger.status()["available_usd"] == pytest.approx(0)
    with pytest.raises(ValueError, match="already has"):
        ledger.allocate("b" * 32, 0.0, tmp_path)
    with pytest.raises(ValueError, match="description"):
        ledger.record_external(0.01, " ", "evidence.md")


def test_paid_reservations_need_an_open_allocation(tmp_path):
    ledger = iteration(tmp_path)
    budget, campaign_id, attempt_id = paid_campaign(tmp_path, ledger, 1.0)
    reservation = budget.reserve(campaign_id, 0.2, attempt_id=attempt_id)
    budget.release(reservation)
    store = budget.store
    other = store.create_run(RunConfig(pack_id="t1", provider_id="priced", repeats=1, budget_usd=1.0))
    with pytest.raises(BudgetExceeded, match="no iteration ledger allocation"):
        budget.reserve(other["campaign_id"], 0.2)
    # 没有费用的请求（本地模型）不需要分配
    budget.release(budget.reserve(other["campaign_id"], 0.0))


def test_closing_returns_unspent_and_unreserved_amount(tmp_path):
    ledger = iteration(tmp_path)
    budget, campaign_id, attempt_id = paid_campaign(tmp_path, ledger, 2.0)
    settled = budget.reserve(campaign_id, 0.3, attempt_id=attempt_id)
    budget.mark_dispatched(settled)
    budget.settle(settled, 0.25)
    uncertain = budget.reserve(campaign_id, 0.4, attempt_id=attempt_id)
    budget.mark_dispatched(uncertain)
    in_flight = budget.reserve(campaign_id, 0.1, attempt_id=attempt_id)
    with pytest.raises(ValueError, match="in flight"):
        ledger.close(campaign_id)
    budget.release(in_flight)
    budget.mark_uncertain(uncertain, "timeout")
    before = ledger.status()["available_usd"]
    closed = ledger.close(campaign_id)
    assert closed["used_usd"] == pytest.approx(0.65)
    assert closed["returned_usd"] == pytest.approx(1.35)
    assert closed["overrun_usd"] == 0
    assert ledger.status()["available_usd"] == pytest.approx(before + 1.35)
    with pytest.raises(BudgetExceeded, match="closed"):
        budget.reserve(campaign_id, 0.1, attempt_id=attempt_id)
    with pytest.raises(ValueError, match="already closed"):
        ledger.close(campaign_id)


def test_overrun_beyond_allocation_draws_on_margin_until_every_paid_dispatch_is_refused(tmp_path):
    ledger = iteration(tmp_path)
    budget, campaign_id, attempt_id = paid_campaign(tmp_path, ledger, 1.0)
    first = budget.reserve(campaign_id, 1.0, attempt_id=attempt_id)
    budget.mark_dispatched(first)
    # spend control 是 best-effort：实际花费超过预留，campaign 停止，超出分配的部分由 margin 承担
    with pytest.raises(BudgetExceeded, match="exceeded reserved cost bound"):
        budget.settle(first, 1.2)
    status = ledger.status()
    assert status["overrun_usd"] == pytest.approx(0.2)
    assert status["margin_remaining_usd"] == pytest.approx(0.3)
    second_budget, second_campaign, second_attempt = paid_campaign(tmp_path / "second", ledger, 1.0)
    reservation = second_budget.reserve(second_campaign, 1.0, attempt_id=second_attempt)
    second_budget.mark_dispatched(reservation)
    with pytest.raises(BudgetExceeded):
        second_budget.settle(reservation, 1.35)
    assert ledger.status()["margin_exhausted"] is True
    with pytest.raises(BudgetExceeded, match="margin is exhausted"):
        ledger.allocate("c" * 32, 0.01, tmp_path)
    with pytest.raises(BudgetExceeded, match="margin is exhausted"):
        second_budget.reserve(second_campaign, 0.01, attempt_id=second_attempt)


# 每日 1,000 token 的额度：可用 900（90 %），每个请求的上限 400
SHARING = TokenRequest("sharing-project", 1000, "complimentary-profile", 400, 60)


def day_entry(ledger: IterationLedger, day: str) -> dict:
    (entry,) = [entry for entry in ledger.status()["complimentary"] if entry["day"] == day]
    return entry


def test_complimentary_requests_hold_their_bound_until_settled(tmp_path):
    ledger = iteration(tmp_path)
    budget, campaign_id, attempt_id = paid_campaign(tmp_path, ledger, 0.01)
    first = budget.reserve(campaign_id, 0.0, attempt_id=attempt_id, tokens=SHARING)
    second = budget.reserve(campaign_id, 0.0, attempt_id=attempt_id, tokens=SHARING)
    # 800 已预留，再加 400 超过可用的 900
    with pytest.raises(BudgetExceeded, match="waits for the quota reset at 00:00 UTC"):
        budget.reserve(campaign_id, 0.0, attempt_id=attempt_id, tokens=SHARING)
    budget.mark_dispatched(first)
    budget.settle(first, 0.0, tokens=100)
    third = budget.reserve(campaign_id, 0.0, attempt_id=attempt_id, tokens=SHARING)
    (day,) = quota_days(datetime.now(timezone.utc), 0)
    entry = day_entry(ledger, day)
    assert (entry["usable_tokens"], entry["settled_tokens"], entry["held_tokens"]) == (900, 100, 800)
    # 未发送的请求释放其 token；用量未知的请求按上限计入
    budget.release(third)
    budget.mark_dispatched(second)
    budget.mark_uncertain(second, "timeout")
    entry = day_entry(ledger, day)
    assert (entry["settled_tokens"], entry["held_tokens"]) == (100, 400)
    assert budget.campaign_summary(campaign_id)["spent_usd"] == 0
    assert all(row["amount_nanos"] == 0 for row in budget.list_reservations(campaign_id))


def test_complimentary_settlement_requires_reported_tokens(tmp_path):
    ledger = iteration(tmp_path)
    budget, campaign_id, attempt_id = paid_campaign(tmp_path, ledger, 1.0)
    complimentary = budget.reserve(campaign_id, 0.0, attempt_id=attempt_id, tokens=SHARING)
    paid = budget.reserve(campaign_id, 0.1, attempt_id=attempt_id)
    for reservation in (complimentary, paid):
        budget.mark_dispatched(reservation)
    with pytest.raises(ValueError, match="settle with reported tokens"):
        budget.settle(complimentary, 0.0)
    with pytest.raises(ValueError, match="settle with reported tokens"):
        budget.settle(paid, 0.05, tokens=10)
    # provider 报告的 token 超过预留上限：实际数照常记录，campaign 停止
    with pytest.raises(BudgetExceeded, match="above the reserved bound"):
        budget.settle(complimentary, 0.0, tokens=450)
    (day,) = quota_days(datetime.now(timezone.utc), 0)
    assert day_entry(ledger, day)["settled_tokens"] == 450


def test_complimentary_requests_need_the_iteration_ledger_and_an_open_allocation(tmp_path):
    ledger = iteration(tmp_path)
    budget, campaign_id, attempt_id = paid_campaign(tmp_path, ledger, 1.0)
    without = BudgetLedger(budget.store)
    with pytest.raises(BudgetExceeded, match="require the iteration ledger"):
        without.reserve(campaign_id, 0.0, attempt_id=attempt_id, tokens=SHARING)
    other = budget.store.create_run(RunConfig(pack_id="t1", provider_id="priced", repeats=1, budget_usd=1.0))
    with pytest.raises(BudgetExceeded, match="no iteration ledger allocation"):
        budget.reserve(other["campaign_id"], 0.0, tokens=SHARING)
    ledger.close(campaign_id)
    with pytest.raises(BudgetExceeded, match="closed"):
        budget.reserve(campaign_id, 0.0, attempt_id=attempt_id, tokens=SHARING)
    assert ledger.status()["complimentary"] == []


def test_a_request_that_may_cross_midnight_counts_against_both_days(tmp_path):
    ledger = iteration(tmp_path)
    ledger.allocate("a" * 32, 0.0, tmp_path)
    late = datetime(2026, 12, 5, 23, 59, 30, tzinfo=timezone.utc)
    assert quota_days(late, 60) == ["2026-12-05", "2026-12-06"]
    assert quota_days(late, 20) == ["2026-12-05"]
    ledger.reserve_tokens("r" * 32, SHARING, campaign_id="a" * 32, started_at=late)
    assert [(entry["day"], entry["held_tokens"]) for entry in ledger.status()["complimentary"]] == [("2026-12-05", 400), ("2026-12-06", 400)]
    # 次日的请求看到跨日请求的上限；另一个额度名称不受影响
    morning = datetime(2026, 12, 6, 8, 0, tzinfo=timezone.utc)
    ledger.reserve_tokens("s" * 32, SHARING, campaign_id="a" * 32, started_at=morning)
    with pytest.raises(BudgetExceeded, match="on 2026-12-06 UTC holds 800 of 900"):
        ledger.reserve_tokens("t" * 32, SHARING, campaign_id="a" * 32, started_at=morning)
    other = TokenRequest("other-quota", 1000, "complimentary-profile", 400, 60)
    ledger.reserve_tokens("u" * 32, other, campaign_id="a" * 32, started_at=morning)


def test_profiles_of_one_quota_must_declare_the_same_daily_tokens(tmp_path):
    ledger = iteration(tmp_path)
    ledger.allocate("a" * 32, 0.0, tmp_path)
    noon = datetime(2026, 12, 6, 12, 0, tzinfo=timezone.utc)
    ledger.reserve_tokens("r" * 32, SHARING, campaign_id="a" * 32, started_at=noon)
    launch = TokenRequest("sharing-project", 1_000_000, "other-profile", 400, 60)
    with pytest.raises(ValueError, match="different daily tokens on 2026-12-06: 1000000 and 1000"):
        ledger.reserve_tokens("s" * 32, launch, campaign_id="a" * 32, started_at=noon)
    # 下一天没有冲突的声明
    ledger.reserve_tokens("s" * 32, launch, campaign_id="a" * 32, started_at=datetime(2026, 12, 7, 12, 0, tzinfo=timezone.utc))


@pytest.mark.parametrize("metadata, message", [
    ({"complimentary_daily_tokens": 250_000}, "complimentary_quota"),
    ({"complimentary_quota": "sharing-project"}, "complimentary_daily_tokens"),
    ({"complimentary_quota": "sharing-project", "complimentary_daily_tokens": 0}, "complimentary_daily_tokens"),
    ({"complimentary_quota": "sharing-project", "complimentary_daily_tokens": True}, "complimentary_daily_tokens"),
])
def test_incomplete_complimentary_settings_are_rejected(metadata, message):
    profile = ProviderProfile(id="priced", model="openai/gpt-6-sol", kind="local", base_url="http://127.0.0.1:9/v1",
                              input_price_per_million=1.0, output_price_per_million=2.0, metadata=metadata)
    with pytest.raises(ValueError, match=message):
        complimentary_quota(profile)


def test_complimentary_profiles_need_prices_for_their_list_price():
    profile = ProviderProfile(id="unpriced", model="openai/gpt-6-sol", kind="local", base_url="http://127.0.0.1:9/v1",
                              metadata={"complimentary_quota": "sharing-project", "complimentary_daily_tokens": 250_000})
    with pytest.raises(ValueError, match="list price"):
        complimentary_quota(profile)
    priced = profile.model_copy(update={"input_price_per_million": 1.0, "output_price_per_million": 2.0})
    assert complimentary_quota(priced) == ("sharing-project", 250_000)
