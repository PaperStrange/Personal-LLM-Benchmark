"""Lifecycle integration through the same service used by browser and CLI."""
import base64
import hashlib
import json
from pathlib import Path

import pytest

from llm_workflow_eval.platform.budget import BudgetExceeded
from llm_workflow_eval.platform.contracts import ProviderProfile
from llm_workflow_eval.platform.service import BenchmarkService, BusyError
from llm_workflow_eval.platform.verifier import VerificationResult, fixture_digest


def result(status="completed", value=1):
    return {"status": status, "output": "complete candidate output", "error": None if status == "completed" else "transport interrupted",
            "scores": {"t1_gates": {"value": value}}, "usage": {"api_cost_usd": 0}, "logs": []}


def test_resume_keeps_completed_work_and_retry_identity(tmp_path, monkeypatch):
    calls = []
    def execute(*args, **kwargs):
        calls.append(kwargs["attempt_id"])
        return result("infrastructure_failure" if len(calls) == 2 else "completed")
    monkeypatch.setattr("llm_workflow_eval.platform.engine.execute_sample", execute)
    service = BenchmarkService(tmp_path)
    first = service.start({"pack_id": "t1", "provider_id": "mock", "repeats": 3}, background=False)
    assert first["status"] == "infrastructure_failure"
    assert first["summary"]["rollouts"] == 2
    resumed = service.resume(first["id"], background=False)
    assert resumed["status"] == "completed"
    assert len(calls) == 4
    assert resumed["summary"]["rollouts"] == 3
    assert resumed["attempts"][2]["parent_attempt_id"] == first["attempts"][1]["id"]
    assert resumed["attempts"][2]["rollout_id"] == first["attempts"][1]["rollout_id"]
    campaign_id = resumed["campaign_id"]
    graded = service.grade(first["id"], background=False)
    assert graded["summary"]["rollouts"] == 3
    assert graded["campaign_id"] == campaign_id
    assert len(graded["grades"]) == 6


def test_candidate_failure_does_not_abort_remaining_samples(tmp_path, monkeypatch):
    responses = iter([result("candidate_failure"), result()])
    monkeypatch.setattr("llm_workflow_eval.platform.engine.execute_sample", lambda *a, **k: next(responses))
    service = BenchmarkService(tmp_path)
    run = service.start({"pack_id": "t1", "provider_id": "mock", "repeats": 2}, background=False)
    assert run["status"] == "completed"
    assert run["summary"]["candidate_failures"] == 1
    assert len(run["grades"]) == 1


def test_effective_profile_change_blocks_regrading(tmp_path, monkeypatch):
    monkeypatch.setattr("llm_workflow_eval.platform.engine.execute_sample", lambda *a, **k: result())
    service = BenchmarkService(tmp_path)
    run = service.start({"pack_id": "t1", "provider_id": "mock", "repeats": 1}, background=False)
    service.profiles["mock"] = service.profiles["mock"].model_copy(update={"model": "mockllm/different"})
    with pytest.raises(ValueError, match="settings changed"):
        service.grade(run["id"], background=False)
    assert len(service.get_run(run["id"])["grades"]) == 1


LIVE_BUNDLE = Path(__file__).resolve().parents[1] / "results/live-probes-2026-12-03/t1-gpt-6-luna-16k-run.bundle.json"
# 已登记价格的本地 judge；端口 9 上没有服务，下面两个测试都在发出任何请求之前停止
PRICED_JUDGE = ProviderProfile(id="priced-local-judge", model="openai/qwen2.5-7b-instruct-q4_k_m", kind="local",
    base_url="http://127.0.0.1:9/v1", input_price_per_million=1.0, output_price_per_million=1.0, max_input_tokens=65536, offline=True,
    metadata={"adapter": "structured", "temperature": 0, "seed": 0, "response_format": "json_object_schema",
              "request_timeout_seconds": 900, "max_output_tokens": 64, "bounded_request": True})


def judged_attempt(tmp_path, output: str, budget: float):
    # 真实 service 与 store；candidate 输出是已提交 live run 的回答或一段未通过 gate 的文本
    bundle = json.loads(LIVE_BUNDLE.read_text(encoding="utf-8"))
    candidate = bundle["records"]["run"]["config"]["provider_config"]["candidate"]
    service = BenchmarkService(tmp_path, profiles=[candidate, PRICED_JUDGE.model_dump(mode="json")])
    config = service._config({"pack_id": "t1", "provider_id": candidate["id"], "judge_profile_id": PRICED_JUDGE.id, "repeats": 1, "budget_usd": budget})
    run = service.store.create_run(config)
    attempt = service.store.create_attempt(run["id"], "legacy-billing-review")
    attempt = service.store.complete_attempt(attempt.id, "completed", output=output)
    return service, config, run, attempt


def reservation_count(service) -> int:
    with service.store.connection() as conn:
        return conn.execute("SELECT COUNT(*) FROM reservations").fetchone()[0]


def test_failed_gate_never_dispatches_judge(tmp_path):
    service, config, run, attempt = judged_attempt(tmp_path, "defective evidence without headings or citations", 1.0)
    service._judge_attempt(attempt, config)
    assert service.get_run(run["id"])["grades"] == []
    assert reservation_count(service) == 0


def test_judge_budget_stop_is_administrative(tmp_path):
    bundle = json.loads(LIVE_BUNDLE.read_text(encoding="utf-8"))
    review = bundle["records"]["attempts"][0]["output"]
    service, config, run, attempt = judged_attempt(tmp_path, review, 0.001)
    # 预算不足以覆盖 judge 请求上限：BudgetExceeded 向上传递给 run 循环，不记录为 judge 失败
    with pytest.raises(BudgetExceeded):
        service._judge_attempt(attempt, config)
    assert service.get_run(run["id"])["grades"] == []
    assert reservation_count(service) == 0


def test_worker_lock_prevents_duplicate_dispatch_and_false_recovery(tmp_path):
    first = BenchmarkService(tmp_path)
    lock = first._acquire()
    try:
        second = BenchmarkService(tmp_path)
        with pytest.raises(BusyError):
            second.start({"pack_id": "t1", "provider_id": "mock"})
        assert second.list_runs() == []
    finally:
        first._release(lock)


def submission(root):
    root.mkdir()
    manifest = {"schema_version": 1, "task_version": "t2-v2", "fixture_digest": fixture_digest(),
                "provenance": {"kind": "simulation", "source": "test"}, "patch": "nested/patch.diff",
                "plan": "nested/PLAN.md", "review": "nested/REVIEW.md", "trace": "trace.json"}
    (root / "nested").mkdir()
    for key in ("patch", "plan", "review", "trace"):
        (root / manifest[key]).write_text(key + " supplied evidence")
    (root / "manifest.json").write_text(json.dumps(manifest))
    return manifest


@pytest.mark.parametrize("status,score", [("passed", 1.0), ("failed", 0.0), ("infrastructure_failure", None)])
def test_t2_persists_before_verification_and_keeps_nested_evidence(tmp_path, monkeypatch, status, score):
    path = tmp_path / "incoming"
    manifest = submission(path)
    service = BenchmarkService(tmp_path / "data")
    def verify(snapshot, **kwargs):
        runs = service.list_runs()
        assert len(runs) == 1 and runs[0]["status"] == "running"
        assert len(service.store.list_attempts(runs[0]["id"])) == 1
        assert (snapshot / manifest["patch"]).read_bytes() == (path / manifest["patch"]).read_bytes()
        return VerificationResult(status, score, fixture_digest=manifest["fixture_digest"], provenance=manifest["provenance"])
    monkeypatch.setattr("llm_workflow_eval.platform.verifier.verify_submission", verify)
    run = service.import_t2(path)
    assert run["config"]["evidence_class"] == "simulation"
    assert run["status"] == ("infrastructure_failure" if score is None else "completed")
    assert len(run["grades"]) == (0 if score is None else 1)
    assert (service.data_dir / "artifacts" / run["id"] / "submission" / manifest["plan"]).is_file()


def test_bundle_roundtrip_preserves_identity_and_rejects_mutation(tmp_path, monkeypatch):
    monkeypatch.setattr("llm_workflow_eval.platform.engine.execute_sample", lambda *a, **k: result())
    source = BenchmarkService(tmp_path / "source")
    run = source.start({"pack_id": "t1", "provider_id": "mock", "repeats": 1}, background=False)
    bundle = source.export_bundle(run["id"])
    destination = BenchmarkService(tmp_path / "destination")
    imported = destination.import_bundle(bundle)
    assert imported["read_only"]
    assert imported["attempts"] == run["attempts"]
    assert imported["config"] == run["config"]
    assert imported["budget"]["spent_usd"] == run["budget"]["spent_usd"]
    assert destination.import_bundle(bundle)["id"] == run["id"]
    with pytest.raises(ValueError, match="read-only"):
        destination.grade(run["id"], background=False)


@pytest.mark.parametrize("unsafe", ["logs", "logs/./a", "logs//a", "logs/../../outside", "/tmp/bad", "artifacts/../bad"])
def test_bundle_paths_are_rejected_before_archive_commit(tmp_path, monkeypatch, unsafe):
    monkeypatch.setattr("llm_workflow_eval.platform.engine.execute_sample", lambda *a, **k: result())
    source = BenchmarkService(tmp_path / "source")
    run = source.start({"pack_id": "t1", "provider_id": "mock", "repeats": 1}, background=False)
    path = source.export_bundle(run["id"])
    payload = json.loads(path.read_text())
    data = b"untrusted"
    payload["artifacts"] = [{"path": unsafe, "sha256": hashlib.sha256(data).hexdigest(), "data": base64.b64encode(data).decode()}]
    path.write_text(json.dumps(payload))
    destination = BenchmarkService(tmp_path / "destination")
    with pytest.raises(ValueError):
        destination.import_bundle(path)
    assert destination.list_runs() == []


@pytest.mark.parametrize("finish", ["completed", "cancelled", "budget_stopped"])
def test_background_regrade_is_active_before_worker_and_preserves_stop(tmp_path, monkeypatch, finish):
    import threading
    monkeypatch.setattr("llm_workflow_eval.platform.engine.execute_sample", lambda *a, **k: result())
    service = BenchmarkService(tmp_path)
    run = service.start({"pack_id": "t1", "provider_id": "mock", "repeats": 2}, background=False)
    entered = threading.Event()
    release = threading.Event()
    grade_run = service._grade_run
    def delayed_grade(run_id, previous_status=None):
        entered.set()
        assert release.wait(5), "test did not release delayed grader"
        return grade_run(run_id, previous_status=previous_status)
    monkeypatch.setattr(service, "_grade_run", delayed_grade)
    if finish == "budget_stopped":
        def exhausted(*args, **kwargs):
            raise BudgetExceeded("regrade budget exhausted")
        monkeypatch.setattr(service, "_save_native_grade", exhausted)
    try:
        active = service.grade(run["id"], background=True)
        assert entered.wait(5)
        # The worker is deliberately blocked before its first database action.
        assert active["status"] == "running"
        assert service.get_run(run["id"])["status"] == "running"
        assert len(service.get_run(run["id"])["grades"]) == 2
        if finish == "cancelled":
            service.cancel(run["id"])
        release.set()
        service._thread.join(5)
        assert not service._thread.is_alive()
        final = service.get_run(run["id"])
        assert final["status"] == finish
        assert final["summary"]["rollouts"] == 2
        assert len(final["grades"]) == (4 if finish == "completed" else 2)
    finally:
        release.set()
        service.close()
