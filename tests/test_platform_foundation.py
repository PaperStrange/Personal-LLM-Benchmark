"""Storage and accounting contracts, including failure recovery and hostile imports."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy

import pytest
from pydantic import ValidationError

from llm_workflow_eval.platform.budget import BudgetExceeded, BudgetLedger, UnknownCost, quote_cost
from llm_workflow_eval.platform.contracts import JudgeResult, ProviderProfile, RunConfig, TaskPack, digest, require_compatible
from llm_workflow_eval.platform.storage import Store


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "state")


def config(**kwargs):
    return RunConfig(pack_id="t1", provider_id="mock", sample_ids=["case-1"], repeats=1, **kwargs)


def test_attempt_written_before_execution_and_completion_immutable(store):
    run = store.create_run(config())
    attempt = store.create_attempt(run["id"], "case-1", artifact_digests={"fixture": "abc"})
    path = store.root / "runs" / run["id"] / "attempts" / attempt.id
    assert (path / "attempt.json").is_file()
    assert not (path / "completion.json").exists()
    assert attempt.config_digest == digest(config())
    done = store.complete_attempt(attempt.id, "completed", output="All evidence retained")
    assert done.output == "All evidence retained"
    assert (path / "completion.json").is_file()
    with pytest.raises(ValueError, match="immutable"):
        store.complete_attempt(attempt.id, "failed")
    assert store.get_attempt(attempt.id).status == "completed"


def test_retry_requires_same_rollout_and_cannot_reuse_success(store):
    run = store.create_run(config())
    first = store.create_attempt(run["id"], "case-1")
    store.complete_attempt(first.id, "candidate_failure", error="refusal")
    with pytest.raises(ValueError, match="latest attempt"):
        store.create_attempt(run["id"], "case-1")
    second = store.create_attempt(run["id"], "case-1", parent_attempt_id=first.id)
    assert second.rollout_id == first.rollout_id
    assert first.id != second.id
    with pytest.raises(ValueError, match="another execution"):
        store.create_attempt(run["id"], "case-2", rollout_id=first.rollout_id)
    store.complete_attempt(second.id, "completed", output="good")
    with pytest.raises(ValueError, match="completed"):
        store.create_attempt(run["id"], "case-1", parent_attempt_id=second.id)
    assert store.summary(run["id"])["rollouts"] == 1


def test_regrade_does_not_add_rollouts_and_failed_gate_cannot_pass(store):
    run = store.create_run(config())
    attempt = store.create_attempt(run["id"], "case-1")
    store.complete_attempt(attempt.id, "completed", output="result")
    one = store.add_grading(attempt.id, JudgeResult(passed=True, deterministic_pass=True))
    two = store.add_grading(attempt.id, JudgeResult(passed=False, deterministic_pass=False))
    assert one.grading_id != two.grading_id
    assert one.rollout_id == two.rollout_id == attempt.rollout_id
    summary = store.summary(run["id"])
    assert summary["rollouts"] == 1
    assert summary["failures"] == 1
    assert summary["successes"] == 0
    with pytest.raises(ValidationError, match="deterministic"):
        JudgeResult(passed=True, deterministic_pass=False)


def test_failure_and_unscored_coverage_are_visible(store):
    run = store.create_run(RunConfig(pack_id="t1", provider_id="mock", sample_ids=["a", "b", "c"], repeats=1))
    failure = store.create_attempt(run["id"], "a")
    store.complete_attempt(failure.id, "candidate_failure")
    infra = store.create_attempt(run["id"], "b")
    store.complete_attempt(infra.id, "infrastructure_failure")
    summary = store.summary(run["id"])
    assert summary["total"] == 3
    assert summary["failures"] == 1
    assert summary["infrastructure_failures"] == 1
    assert summary["unscored"] == 2
    assert summary["coverage"] == pytest.approx(1 / 3)
    assert summary["success_rate"] == 0


def test_recovery_keeps_success_and_marks_inflight_uncertain(store):
    run = store.create_run(config())
    store.update_run(run["id"], "running")
    attempt = store.create_attempt(run["id"], "case-1")
    ledger = BudgetLedger(store)
    reservation = ledger.reserve(run["campaign_id"], 10, attempt_id=attempt.id)
    ledger.mark_dispatched(reservation)
    assert store.recover_interrupted() == 1
    assert store.get_attempt(attempt.id).status == "interrupted"
    assert store.get_run(run["id"])["status"] == "interrupted"
    assert ledger.campaign_summary(run["campaign_id"])["uncertain_usd"] == 10
    retry = store.create_attempt(run["id"], "case-1", parent_attempt_id=attempt.id)
    assert retry.rollout_id == attempt.rollout_id


def test_atomic_budget_reservations_do_not_oversubscribe(store):
    run = store.create_run(config(budget_usd=1))
    ledger = BudgetLedger(store)
    def reserve():
        try:
            return ledger.reserve(run["campaign_id"], .6)
        except BudgetExceeded:
            return None
    with ThreadPoolExecutor(max_workers=8) as pool:
        outcomes = list(pool.map(lambda _: reserve(), range(8)))
    assert sum(value is not None for value in outcomes) == 1
    assert ledger.campaign_summary(run["campaign_id"])["reserved_usd"] == .6


def test_timeout_reservation_cannot_be_released_or_dispatched_again(store):
    run = store.create_run(config(budget_usd=1))
    ledger = BudgetLedger(store)
    reservation = ledger.reserve(run["campaign_id"], .8)
    ledger.mark_dispatched(reservation)
    ledger.mark_uncertain(reservation, "timeout")
    with pytest.raises(ValueError):
        ledger.release(reservation)
    with pytest.raises(ValueError):
        ledger.mark_dispatched(reservation)
    with pytest.raises(BudgetExceeded):
        ledger.reserve(run["campaign_id"], .3, kind="judge")
    ledger.settle(reservation, .5)
    assert ledger.campaign_summary(run["campaign_id"])["spent_usd"] == .5
    with pytest.raises(ValueError):
        ledger.settle(reservation, 0)


def test_budget_covers_regrade_and_resume_same_campaign(store):
    run = store.create_run(config(budget_usd=1))
    ledger = BudgetLedger(store)
    first = ledger.reserve(run["campaign_id"], .6)
    ledger.settle(first, .6)
    resumed = store.create_run(config(budget_usd=1), campaign_id=run["campaign_id"])
    assert resumed["campaign_id"] == run["campaign_id"]
    with pytest.raises(BudgetExceeded):
        ledger.reserve(resumed["campaign_id"], .5, kind="judge")
    with pytest.raises(ValueError, match="immutable"):
        store.create_run(config(budget_usd=2), campaign_id=run["campaign_id"])


def test_pricing_requires_known_bounded_cost():
    profile = ProviderProfile(id="paid", model="test", kind="api")
    with pytest.raises(UnknownCost):
        quote_cost(profile, 100, 100)
    profile = profile.model_copy(update={"input_price_per_million": 2, "output_price_per_million": 10})
    assert quote_cost(profile, 1000, 200) == .004
    with pytest.raises(UnknownCost):
        quote_cost(profile, 1_000_000, 100)
    with pytest.raises(ValidationError):
        ProviderProfile(id="paid", model="test", input_price_per_million=float("nan"))


def test_comparison_cohorts_and_provenance(store):
    one = config()
    assert require_compatible([one, one.model_copy(update={"budget_usd": 50})]) == one.cohort_digest
    for update in [{"provider_id": "other"}, {"fixture_digest": "different"}, {"evidence_class": "simulation"}, {"judge_profile_id": "other"}]:
        with pytest.raises(ValueError, match="incompatible"):
            require_compatible([one, one.model_copy(update=update)])
    run = store.create_run(config(evidence_class="simulation"))
    attempt = store.create_attempt(run["id"], "case-1")
    store.complete_attempt(attempt.id, "completed")
    with pytest.raises(ValueError, match="provenance"):
        store.add_grading(attempt.id, JudgeResult())


def test_export_import_roundtrip_is_readonly_and_preserves_identity(store, tmp_path):
    run = store.create_run(config())
    attempt = store.create_attempt(run["id"], "case-1")
    store.complete_attempt(attempt.id, "completed", output="retained")
    grade = store.add_grading(attempt.id, JudgeResult(passed=True))
    ledger = BudgetLedger(store)
    reservation = ledger.reserve(run["campaign_id"], .5)
    ledger.mark_uncertain(reservation, "disconnected")
    store.update_run(run["id"], "completed")
    payload = store.export_run(run["id"])
    other = Store(tmp_path / "imported")
    imported = other.import_run(payload)
    assert imported["read_only"] is True
    assert other.export_run(run["id"]) == payload
    assert other.import_run(payload)["id"] == run["id"]
    assert other.list_grades(run["id"])[0].grading_id == grade.grading_id
    with pytest.raises(ValueError, match="read-only"):
        other.update_run(run["id"], "running")
    with pytest.raises(ValueError, match="read-only"):
        BudgetLedger(other).reserve(run["campaign_id"], 0)
    altered = deepcopy(payload)
    altered["attempts"][0]["output"] = "forged"
    with pytest.raises(ValueError, match="conflicts"):
        other.import_run(altered)
    altered = deepcopy(payload)
    altered["run"]["config"]["provider_id"] = "forged"
    with pytest.raises(ValueError, match="digest"):
        Store(tmp_path / "bad").import_run(altered)


def test_manifest_paths_are_confined():
    for path in ["../secret", "/etc/passwd", "foo/../../secret", "..\\secret"]:
        with pytest.raises(ValidationError):
            TaskPack(id="x", name="x", revision="1", kind="t1", fixture_files=[path])


def test_orphan_completion_reconciles_after_crash(store):
    run = store.create_run(config())
    attempt = store.create_attempt(run["id"], "case-1")
    # Simulate the precise crash window: durable completion file, rolled-back DB update.
    completion = attempt.model_copy(update={"status": "completed", "output": "preserved success", "completed_at": "2026-12-02T00:00:00+00:00"})
    path = store.root / "runs" / run["id"] / "attempts" / attempt.id / "completion.json"
    path.write_text(completion.model_dump_json())
    assert store.recover_interrupted() == 1
    restored = store.get_attempt(attempt.id)
    assert restored.status == "completed"
    assert restored.output == "preserved success"
    assert restored.rollout_id == attempt.rollout_id


def test_orphan_completion_rejects_stale_evidence(store):
    run = store.create_run(config())
    attempt = store.create_attempt(run["id"], "case-1")
    completion = attempt.model_copy(update={"status": "completed", "rollout_id": "f" * 32, "completed_at": "2026-12-02"})
    path = store.root / "runs" / run["id"] / "attempts" / attempt.id / "completion.json"
    path.write_text(completion.model_dump_json())
    with pytest.raises(ValueError, match="source identity"):
        store.recover_interrupted()
    assert store.get_attempt(attempt.id).status == "running"


def test_grading_must_match_pinned_rubric_and_judge(store):
    run = store.create_run(config(rubric_id="t1-v2", judge_profile_id="local-judge"))
    attempt = store.create_attempt(run["id"], "case-1")
    store.complete_attempt(attempt.id, "completed")
    with pytest.raises(ValueError, match="rubric"):
        store.add_grading(attempt.id, JudgeResult())
    with pytest.raises(ValueError, match="judge"):
        store.add_grading(attempt.id, JudgeResult(rubric_id="t1-v2", judge_id="different-judge"))
    store.add_grading(attempt.id, JudgeResult(rubric_id="t1-v2", judge_id="local-judge"))
    with pytest.raises(ValidationError, match="safe opaque"):
        JudgeResult(grading_id="../outside")


def test_priced_local_profile_is_accounted():
    profile = ProviderProfile(id="local-api", model="test", kind="local", input_price_per_million=2, output_price_per_million=10)
    assert quote_cost(profile, 1000, 200) == .004
    with pytest.raises(UnknownCost):
        quote_cost(profile.model_copy(update={"output_price_per_million": None}), 1000, 200)


@pytest.mark.parametrize("field", ["id", "campaign_id"])
@pytest.mark.parametrize("bad_id", ["../../escape", "/tmp/escape", "UPPERCASE", "a" * 33, ""])
def test_import_rejects_path_and_noncanonical_ids(store, tmp_path, field, bad_id):
    run = store.create_run(config())
    payload = store.export_run(run["id"])
    payload["run"][field] = bad_id
    with pytest.raises(ValueError, match="safe opaque"):
        Store(tmp_path / "destination").import_run(payload)


def test_import_rejects_duplicate_rollouts_cycles_and_failed_grades(store, tmp_path):
    run = store.create_run(config())
    first = store.create_attempt(run["id"], "case-1")
    store.complete_attempt(first.id, "candidate_failure")
    second = store.create_attempt(run["id"], "case-1", parent_attempt_id=first.id)
    store.complete_attempt(second.id, "completed")
    store.add_grading(second.id, JudgeResult(passed=True))
    payload = store.export_run(run["id"])
    bad = deepcopy(payload)
    bad["attempts"][1]["rollout_id"] = "f" * 32
    with pytest.raises(ValueError, match="multiple rollout"):
        Store(tmp_path / "duplicate").import_run(bad)
    bad = deepcopy(payload)
    bad["attempts"][0]["parent_attempt_id"] = second.id
    with pytest.raises(ValueError, match="cycles"):
        Store(tmp_path / "cycle").import_run(bad)
    bad = deepcopy(payload)
    bad["grades"][0]["attempt_id"] = first.id
    with pytest.raises(ValueError, match="provenance"):
        Store(tmp_path / "failed-grade").import_run(bad)


def test_cost_bound_violation_stops_additional_calls(store):
    run = store.create_run(config())
    ledger = BudgetLedger(store)
    reserved = ledger.reserve(run["campaign_id"], .1)
    with pytest.raises(BudgetExceeded, match="exceeded"):
        ledger.settle(reserved, .2)
    assert ledger.campaign_summary(run["campaign_id"])["spent_usd"] == .2
    with pytest.raises(BudgetExceeded, match="stopped"):
        ledger.reserve(run["campaign_id"], .1)


def test_recovery_preserves_imported_dispatched_ledger(store, tmp_path):
    run = store.create_run(config())
    ledger = BudgetLedger(store)
    reservation = ledger.reserve(run["campaign_id"], 1)
    ledger.mark_dispatched(reservation)
    payload = store.export_run(run["id"])
    imported = Store(tmp_path / "archive")
    imported.import_run(payload)
    assert imported.recover_interrupted() == 0
    assert imported.export_run(run["id"]) == payload


def test_subjective_grade_preserves_independent_gate_metrics(store):
    run = store.create_run(config(judge_profile_id="judge"))
    attempt = store.create_attempt(run["id"], "case-1")
    store.complete_attempt(attempt.id, "completed")
    store.add_grading(attempt.id, JudgeResult(passed=True, deterministic_pass=True, scores={"gate": 1}))
    store.add_grading(attempt.id, JudgeResult(judge_id="judge", deterministic_pass=True, scores={"composite": .73}))
    result = store.summary(run["id"])
    assert result["successes"] == 1
    assert result["unscored"] == 0
    assert result["metric_kind"] == "deterministic_gate"
    assert result["subjective_scored"] == 1
    assert result["subjective_means"] == {"composite": .73}
    assert result["metrics"] == {"gate": 1}
    store.add_grading(attempt.id, JudgeResult(judge_id="judge", status="failed", deterministic_pass=True))
    result = store.summary(run["id"])
    assert result["successes"] == 1
    assert result["judge_failures"] == 1
    assert result["subjective_scored"] == 0
    assert result["subjective_means"] == {}


def test_orphan_grading_recovered_without_another_judge_call(store):
    run = store.create_run(config())
    attempt = store.create_attempt(run["id"], "case-1")
    store.complete_attempt(attempt.id, "completed", output="saved")
    grade = JudgeResult(attempt_id=attempt.id, rollout_id=attempt.rollout_id, deterministic_pass=True, passed=True)
    path = store.root / "runs" / run["id"] / "gradings" / f"{grade.grading_id}.json"
    path.parent.mkdir()
    path.write_text(grade.model_dump_json())
    assert store.recover_interrupted() == 1
    assert store.list_grades(run["id"]) == [grade]
    assert store.add_grading(attempt.id, grade) == grade
    assert len(store.list_grades(run["id"])) == 1


def test_simulation_backend_cannot_claim_real_profile_kind():
    for kind in ("local", "api"):
        with pytest.raises(ValidationError, match="kind='mock'"):
            ProviderProfile(id="spoof", model="mockllm/model", kind=kind)
    with pytest.raises(ValidationError, match="mock profiles"):
        ProviderProfile(id="spoof", model="openai/real-model", kind="mock")
    assert ProviderProfile(id="mock", model="mockllm/model", kind="mock").kind == "mock"
