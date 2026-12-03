import json
import os
from pathlib import Path

import pytest

from llm_workflow_eval.platform.budget import BudgetExceeded, BudgetLedger, IterationLedger
from llm_workflow_eval.platform.contracts import RunConfig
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
